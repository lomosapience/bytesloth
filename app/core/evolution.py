"""Character Progression & Daily AI Evolution Proposal Engine (`agy` CLI prompt generator).

Designed for ultra-low token usage on Raspberry Pi Zero 2 W:
- Samples up to 4 diverse 1-bit 250x122 screen screenshots per day (~1.6 KB each) into
  `./data/snapshots/YYYY-MM-DD/` (auto-pruned after 7 days).
- Computes pure-Python daily telemetry metrics from `./data/behavior_log.jsonl`.
- Once per day (at configurable `EVOLUTION_HOUR`, or on-demand via Web UI), sends ONE
  compact multimodal Gemini request containing the daily metrics, recent JSONL behavior
  transitions, and a single stitched 2x2 screenshot contact sheet (saving ~75% vision tokens)
  to produce an actionable `agy` CLI change proposal saved in `./data/proposals/`.
"""

from __future__ import annotations

import asyncio
import io
import json
import logging
import shutil
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Literal

from PIL import Image, ImageDraw
from pydantic import BaseModel, Field

from app.config import Settings
from app.core.brain import BehaviorLogStore
from app.core.model_router import ModelRouter
from app.core.persistence import atomic_write_text
from app.models import HistoryEntry

logger = logging.getLogger(__name__)

EVOLUTION_SYSTEM_PROMPT = """You are the lead product designer and systems architect evolving ByteSloth — an open-source, plugin-driven cyber-sloth e-ink companion (250x122 1-bit Waveshare display, Raspberry Pi Zero 2 W, Python/FastAPI).

Your job: review today's structured behavior metrics, recent JSONL behavior transitions, and the stitched 2x2 e-ink screen contact sheet, then propose ONE concrete, high-impact progression upgrade that makes ByteSloth feel more alive, expressive, witty, or useful.

Rules:
1. Strictly English.
2. Ground your observations in the actual logs and screenshots provided (e.g., repetitive moods, underused plugins, visual spacing/readability on the 250x122 screen, missing time-of-day/seasonal behaviors, new sprite emotions, or sharper system prompt personality).
3. Write `agy_prompt` as a crystal-clear, self-contained engineering prompt ready to paste directly into the `agy` CLI coding agent. Reference actual repository conventions:
   - `./plugins/<id>/` (`plugin.yaml`, `provider.py`, 4-frame `100x102` 1-bit sprites)
   - `.agent/skills/slice-character-sprites/SKILL.md` and `.agent/skills/create-bytesloth-plugin/SKILL.md`
   - `app/core/brain.py`, `app/core/renderer.py`, `app/core/service.py`
   - Keep Raspberry Pi Zero 2 W RAM under 150 MB and captions <= 70 plain ASCII chars.
"""


class EvolutionProposalOutput(BaseModel):
    """Structured output returned by Gemini for a daily ByteSloth evolution proposal."""

    category: Literal["new_plugin", "new_sprites", "system_prompt", "code_improvement", "renderer_ui"]
    title: str = Field(description="Concise proposal title (<= 80 chars).")
    observations: list[str] = Field(
        description="2-4 concrete observations from today's logs and screen snapshots."
    )
    expected_impact: str = Field(
        description="1-2 sentences describing how this improves ByteSloth's personality or UX."
    )
    agy_prompt: str = Field(
        description="Complete, self-contained English prompt ready to feed directly into `agy` CLI."
    )


class EvolutionProposal(EvolutionProposalOutput):
    """Persisted evolution proposal with lifecycle status and metadata."""

    id: str
    created_at: str
    date_key: str
    status: Literal["pending", "applied", "dismissed"] = "pending"
    used_llm: bool = False
    model: str = ""
    snapshot_count: int = 0
    metrics: dict[str, Any] = Field(default_factory=dict)
    prompt_file: str = ""


class SnapshotSampler:
    """Captures up to 4 diverse 250x122 1-bit screen snapshots per day & stitches a 2x2 sheet."""

    def __init__(self, snapshots_dir: Path, max_per_day: int = 4, keep_days: int = 7) -> None:
        self.snapshots_dir = snapshots_dir
        self.max_per_day = max_per_day
        self.keep_days = keep_days
        self.snapshots_dir.mkdir(parents=True, exist_ok=True)
        self._seen_keys_today: dict[str, set[str]] = {}

    def _day_dir(self, day_key: str) -> Path:
        d = self.snapshots_dir / day_key
        d.mkdir(parents=True, exist_ok=True)
        return d

    def prune_old_days(self, today: date) -> None:
        cutoff = today - timedelta(days=self.keep_days)
        for child in self.snapshots_dir.iterdir():
            if not child.is_dir():
                continue
            try:
                d = date.fromisoformat(child.name)
                if d < cutoff:
                    shutil.rmtree(child, ignore_errors=True)
            except ValueError:
                continue

    def maybe_capture(
        self,
        png_bytes: bytes,
        *,
        plugin_id: str,
        emotion: str,
        now_local: datetime,
    ) -> Path | None:
        """Save up to `max_per_day` distinct plugin/emotion screen snapshots per day."""
        day_key = now_local.date().isoformat()
        day_dir = self._day_dir(day_key)
        existing = sorted(day_dir.glob("*.png"))
        if len(existing) >= self.max_per_day:
            return None

        seen = self._seen_keys_today.setdefault(day_key, set())
        state_key = f"{plugin_id}/{emotion}"
        # Prefer diverse states; allow same state only if zero snapshots captured yet today
        if existing and state_key in seen:
            return None

        fname = f"{now_local.strftime('%H%M%S')}_{plugin_id}_{emotion}.png"
        out_path = day_dir / fname
        out_path.write_bytes(png_bytes)
        seen.add(state_key)
        self.prune_old_days(now_local.date())
        return out_path

    def list_day_snapshots(self, day_key: str) -> list[Path]:
        d = self.snapshots_dir / day_key
        if not d.exists():
            return []
        return sorted(d.glob("*.png"))[: self.max_per_day]

    def build_contact_sheet_png(self, day_key: str) -> tuple[bytes | None, int]:
        """Stitch up to 4 daily 250x122 screenshots into ONE 2x2 sheet (512x256) for 1 vision call."""
        files = self.list_day_snapshots(day_key)
        if not files:
            return None, 0

        W, H = 250, 122
        pad = 4
        sheet = Image.new("L", (W * 2 + pad * 3, H * 2 + pad * 3), 180)
        draw = ImageDraw.Draw(sheet)
        positions = [
            (pad, pad),
            (W + pad * 2, pad),
            (pad, H + pad * 2),
            (W + pad * 2, H + pad * 2),
        ]

        for path, (x, y) in zip(files, positions):
            try:
                with Image.open(path) as img:
                    sheet.paste(img.convert("L"), (x, y))
            except Exception:
                continue

        # Subtle divider border around any empty quadrant
        for idx in range(len(files), 4):
            x, y = positions[idx]
            draw.rectangle([x, y, x + W - 1, y + H - 1], fill=230, outline=120)

        buf = io.BytesIO()
        sheet.save(buf, format="PNG", optimize=True)
        return buf.getvalue(), len(files)


def compute_daily_metrics(entries: list[HistoryEntry], day_key: str) -> dict[str, Any]:
    """Compute pure-Python daily behavior telemetry (zero LLM tokens)."""
    day_entries = [e for e in entries if e.timestamp.startswith(day_key)]
    target = day_entries if day_entries else entries[:25]

    plugin_counts = Counter(e.plugin_id for e in target)
    emotion_counts = Counter(f"{e.plugin_id}/{e.emotion}" for e in target)
    trigger_counts = Counter(e.trigger.split(":")[0] for e in target)

    captions = [e.caption for e in target]
    unique_captions = len({c.lower() for c in captions})
    avg_cap_len = round(sum(len(c) for c in captions) / len(captions), 1) if captions else 0.0
    llm_count = sum(1 for e in target if e.used_llm)
    manual_overrides = sum(
        1 for e in target if e.trigger.startswith(("manual_", "custom_", "scenario:"))
    )

    return {
        "date": day_key,
        "total_transitions": len(target),
        "llm_decisions": llm_count,
        "fallback_or_sleep_decisions": len(target) - llm_count,
        "manual_overrides": manual_overrides,
        "unique_captions": unique_captions,
        "caption_diversity_ratio": round(unique_captions / len(captions), 2) if captions else 1.0,
        "avg_caption_length": avg_cap_len,
        "top_plugins": dict(plugin_counts.most_common(6)),
        "top_emotions": dict(emotion_counts.most_common(6)),
        "triggers": dict(trigger_counts),
    }


class EvolutionEngine:
    """Generates and stores daily AI change proposals ready to feed to `agy` CLI."""

    def __init__(
        self,
        settings: Settings,
        behavior_log: BehaviorLogStore,
        *,
        model_router: ModelRouter | None = None,
    ) -> None:
        self.settings = settings
        self.behavior_log = behavior_log
        self.model_router = model_router
        self.proposals_dir = settings.data_path / "proposals"
        self.proposals_file = self.proposals_dir / "proposals.jsonl"
        self.sampler = SnapshotSampler(settings.data_path / "snapshots")
        self.proposals_dir.mkdir(parents=True, exist_ok=True)
        self._proposals: list[EvolutionProposal] = self._load()

    def _load(self) -> list[EvolutionProposal]:
        if not self.proposals_file.exists():
            return []
        items: list[EvolutionProposal] = []
        for line in self.proposals_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                items.append(EvolutionProposal.model_validate_json(line))
            except Exception:
                continue
        items.reverse()
        return items[:50]

    def _save_all(self) -> None:
        chronological = list(reversed(self._proposals[:50]))
        lines = [p.model_dump_json() for p in chronological]
        atomic_write_text(self.proposals_file, "\n".join(lines) + ("\n" if lines else ""))

    def list_proposals(self, limit: int = 20) -> list[EvolutionProposal]:
        return list(self._proposals[:limit])

    def update_status(
        self, proposal_id: str, status: Literal["pending", "applied", "dismissed"]
    ) -> EvolutionProposal:
        for p in self._proposals:
            if p.id == proposal_id:
                p.status = status
                self._save_all()
                return p
        raise KeyError(f"Unknown proposal: {proposal_id!r}")

    def _write_prompt_markdown(self, proposal: EvolutionProposal) -> Path:
        md_path = self.proposals_dir / f"{proposal.id}.md"
        obs_md = "\n".join(f"- {o}" for o in proposal.observations)
        md = (
            f"# ByteSloth Evolution Proposal: {proposal.title}\n\n"
            f"- **ID:** `{proposal.id}`\n"
            f"- **Category:** `{proposal.category}`\n"
            f"- **Created:** `{proposal.created_at}`\n"
            f"- **Model:** `{proposal.model}`\n\n"
            f"## Observations\n{obs_md}\n\n"
            f"## Expected Impact\n{proposal.expected_impact}\n\n"
            f"## Ready-to-Run `agy` CLI Prompt\n\n"
            f"```text\n{proposal.agy_prompt}\n```\n"
        )
        atomic_write_text(md_path, md)
        return md_path

    def _fallback_proposal(
        self, day_key: str, metrics: dict[str, Any], snap_count: int, reason: str
    ) -> EvolutionProposalOutput:
        top_plugin = next(iter(metrics.get("top_plugins", {})), "core_hoodie")
        return EvolutionProposalOutput(
            category="new_sprites",
            title=f"Expand {top_plugin} personality and visual variety",
            observations=[
                f"Recorded {metrics.get('total_transitions', 0)} behavior transitions on {day_key}.",
                f"Most active plugin was `{top_plugin}` with {snap_count} screen snapshot(s) captured.",
                f"Generated locally ({reason}) without burning external tokens.",
            ],
            expected_impact="Adds fresh visual poses and sharper time-of-day reactions so the sloth feels more dynamic across long sessions.",
            agy_prompt=(
                f"Follow `.agent/skills/create-bytesloth-plugin/SKILL.md` and "
                f"`.agent/skills/slice-character-sprites/SKILL.md` to expand `{top_plugin}` in ByteSloth:\n"
                f"1. Add 2 new time-of-day moods to `plugins/{top_plugin}/plugin.yaml` and `provider.py`.\n"
                f"2. Generate 4-frame `100x102` 1-bit animated sprites via `scripts/generate_anim_frames.py`.\n"
                f"3. Refine `persona_hint` so captions stay <= 70 plain ASCII chars with fresh Stockholm developer humor.\n"
                f"4. Verify with `pytest` and inspect `./data/anim_previews/`."
            ),
        )

    async def generate_proposal(
        self,
        *,
        installed_plugins: list[dict[str, Any]],
        now_local: datetime,
    ) -> EvolutionProposal:
        """Generate ONE daily evolution proposal using compact JSON metrics + 1 stitched 2x2 screenshot."""
        day_key = now_local.date().isoformat()
        entries = self.behavior_log.get_recent_entries(limit=60)
        metrics = compute_daily_metrics(entries, day_key)
        sheet_png, snap_count = self.sampler.build_contact_sheet_png(day_key)
        recent_log = self.behavior_log.format_recent_for_llm(limit=15)

        plugin_summary = [
            {
                "id": p["id"],
                "priority": p["priority"],
                "enabled": p["enabled"],
                "emotions": list(p.get("sprites", {}).keys()),
                **(
                    {
                        "scheduled_events": [
                            {
                                "date": ev.get("date"),
                                "time": ev.get("time"),
                                "description": ev.get("description"),
                                "emotion": ev.get("emotion"),
                                "fit_quality": ev.get("fit_quality"),
                            }
                            for ev in (p.get("settings") or {}).get("events", [])
                            if isinstance(ev, dict)
                        ][:10]
                    }
                    if any(
                        f.get("type") in {"date_events", "calendar_events"}
                        for f in (p.get("settings_schema") or [])
                    )
                    and (p.get("settings") or {}).get("events")
                    else {}
                ),
            }
            for p in installed_plugins
        ]
        past_titles = [p.title for p in self._proposals[:8]]

        prompt_text = (
            f"Date: {day_key} ({now_local.strftime('%A %H:%M')})\n"
            f"Installed Plugins:\n{json.dumps(plugin_summary, ensure_ascii=True)}\n\n"
            f"Daily Behavior Metrics:\n{json.dumps(metrics, ensure_ascii=True, indent=2)}\n\n"
            f"Recent Behavior Transitions (JSONL summary):\n{recent_log}\n\n"
            f"Previously Proposed Titles (do NOT repeat):\n{json.dumps(past_titles, ensure_ascii=True)}\n\n"
            f"Attached image: 2x2 contact sheet of today's actual 250x122 1-bit e-ink display frames "
            f"({snap_count} frame(s) captured).\n"
            f"Propose ONE specific, exciting, implementable ByteSloth progression upgrade formatted "
            f"as an `agy` CLI prompt."
        )

        used_llm = False
        model_used = "autonomous-soul"
        parsed: EvolutionProposalOutput | None = None

        if self.model_router is not None and self.model_router.has_enabled_providers():
            res = await self.model_router.generate_structured(
                EvolutionProposalOutput,
                system_instruction=EVOLUTION_SYSTEM_PROMPT,
                user_prompt=prompt_text,
                temperature=0.85,
                max_output_tokens=700,
                image_bytes=sheet_png,
                image_mime="image/png",
            )
            if res is not None:
                parsed = res.parsed
                used_llm = True
                model_used = f"{res.provider_name} [{res.model}]"
            else:
                parsed = self._fallback_proposal(day_key, metrics, snap_count, "all providers offline")
                model_used = "autonomous-soul"
        else:
            api_key = self.settings.gemini_api_key.strip()
            if api_key:
                try:
                    from google import genai
                    from google.genai import types

                    client = genai.Client(api_key=api_key)
                    contents: list[Any] = [prompt_text]
                    if sheet_png is not None:
                        contents.append(
                            types.Part.from_bytes(data=sheet_png, mime_type="image/png")
                        )

                    response = await asyncio.to_thread(
                        client.models.generate_content,
                        model=self.settings.gemini_model,
                        contents=contents,
                        config=types.GenerateContentConfig(
                            system_instruction=EVOLUTION_SYSTEM_PROMPT,
                            response_mime_type="application/json",
                            response_schema=EvolutionProposalOutput,
                            temperature=0.85,
                            max_output_tokens=700,
                        ),
                    )
                    parsed = getattr(response, "parsed", None)
                    if parsed is None and response.text:
                        parsed = EvolutionProposalOutput.model_validate_json(response.text.strip())
                    if parsed is not None:
                        used_llm = True
                        model_used = self.settings.gemini_model
                except Exception as exc:
                    logger.warning("Evolution proposal Gemini call failed: %s", exc)
                    parsed = self._fallback_proposal(day_key, metrics, snap_count, type(exc).__name__)
                    model_used = "fallback-on-error"

        if parsed is None:
            parsed = self._fallback_proposal(day_key, metrics, snap_count, "no LLM provider")

        seq = sum(1 for p in self._proposals if p.date_key == day_key) + 1
        prop_id = f"{day_key}_{seq:02d}"
        proposal = EvolutionProposal(
            id=prop_id,
            created_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
            date_key=day_key,
            category=parsed.category,
            title=parsed.title,
            observations=parsed.observations,
            expected_impact=parsed.expected_impact,
            agy_prompt=parsed.agy_prompt,
            status="pending",
            used_llm=used_llm,
            model=model_used,
            snapshot_count=snap_count,
            metrics=metrics,
            prompt_file=f"data/proposals/{prop_id}.md",
        )
        self._write_prompt_markdown(proposal)
        self._proposals.insert(0, proposal)
        self._proposals = self._proposals[:50]
        self._save_all()
        return proposal

    def register_custom_proposal(
        self,
        output: EvolutionProposalOutput,
        *,
        now_local: datetime,
        used_llm: bool,
        model: str,
        metrics: dict[str, Any] | None = None,
    ) -> EvolutionProposal:
        """Persist an AI-triggered proposal (e.g., from adding a new event in Admin Dashboard)."""
        day_key = now_local.date().isoformat()
        seq = sum(1 for p in self._proposals if p.date_key == day_key) + 1
        prop_id = f"{day_key}_{seq:02d}"
        proposal = EvolutionProposal(
            id=prop_id,
            created_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
            date_key=day_key,
            category=output.category,
            title=output.title,
            observations=output.observations,
            expected_impact=output.expected_impact,
            agy_prompt=output.agy_prompt,
            status="pending",
            used_llm=used_llm,
            model=model,
            snapshot_count=0,
            metrics=metrics or {},
            prompt_file=f"data/proposals/{prop_id}.md",
        )
        self._write_prompt_markdown(proposal)
        self._proposals.insert(0, proposal)
        self._proposals = self._proposals[:50]
        self._save_all()
        return proposal
