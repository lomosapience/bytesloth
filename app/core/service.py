"""Core ByteSloth v2.0 service: Priority Model Router, Living Soul Engine, Dual-Loop Runtime."""

from __future__ import annotations

import asyncio
import copy
import json
import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any, AsyncIterator, Literal

from app.config import Settings
from app.core.brain import BehaviorLogStore, BrainResult, SlothBrain, make_history_entry
from app.core.evolution import (
    AutoPatchSettingTweak,
    AutoPatchSpec,
    EvolutionEngine,
    EvolutionProposalOutput,
    EvolutionUnavailableError,
    compute_daily_metrics,
)
from app.core.model_router import ModelRouter
from app.core.persistence import RuntimeStateStore, atomic_write_json, atomic_write_text, format_sloth_age
from app.core.plugin_base import PluginContext, PluginRuntime
from app.core.plugin_manager import LoadedPlugin, PluginManager, ResolvedContext
from app.core.registry import PluginRegistryClient
from app.core.renderer import FrameRenderer
from app.core.soul import (
    BUILTIN_STAT_KEYS,
    CustomStat,
    EvolvedDialogueRule,
    SoulEngine,
    format_isolation_duration,
)
from app.display import create_display_driver
from app.display.base import DisplayDriver
from app.models import ActiveFrameState, sanitize_caption

logger = logging.getLogger(__name__)

_SIGNAL_ALLOWLIST: frozenset[str] = frozenset(
    {
        "timestamp",
        "source",
        "plugin_id",
        "signal_label",
        "user_message",
        "reply",
        "feedback_signal",
        "memory_note",
        "summary",
    }
)


def _compact_evolution_signal(sig: dict[str, Any]) -> dict[str, Any]:
    """Keep only concise, high-signal evolution fields and drop noisy per-turn state snapshots."""
    out: dict[str, Any] = {}
    for k, v in sig.items():
        if k not in _SIGNAL_ALLOWLIST or v is None or v == "":
            continue
        if isinstance(v, str):
            out[k] = v[:140]
        elif isinstance(v, (int, float, bool)):
            out[k] = v
    return out


class ByteSlothService:
    """Decouples the slow AI Brain Loop (15 min) from the fast Animation Ticker Loop (0.33s / 3.5s)."""

    def __init__(
        self,
        settings: Settings,
        *,
        plugin_manager: PluginManager | None = None,
        registry: PluginRegistryClient | None = None,
        model_router: ModelRouter | None = None,
        soul: SoulEngine | None = None,
        brain: SlothBrain | None = None,
        display: DisplayDriver | None = None,
        history: BehaviorLogStore | None = None,
    ) -> None:
        self.settings = settings
        self.plugin_manager = plugin_manager or PluginManager(settings)
        self.registry = registry or PluginRegistryClient(settings, self.plugin_manager)
        self.runtime_store = RuntimeStateStore(settings.data_path / "runtime_state.json")

        saved_rt = self.runtime_store.state
        if not saved_rt.sloth_birth_date:
            saved_rt.sloth_birth_date = datetime.now(self.plugin_manager._tz).date().isoformat()
            self.runtime_store.save()

        self.model_router = model_router or (brain.router if brain is not None else ModelRouter(settings))
        self.soul = soul or (
            brain.soul
            if brain is not None
            else SoulEngine(
                settings.data_path / "soul",
                birth_date_iso=saved_rt.sloth_birth_date,
                tz_name=settings.timezone,
            )
        )
        self.brain = brain or SlothBrain(
            settings,
            model_router=self.model_router,
            soul=self.soul,
            sprite_registry=self.plugin_manager.sprite_registry,
        )
        self.renderer = FrameRenderer(self.plugin_manager, custom_font_path=settings.font_path)
        self.display = display or create_display_driver(settings)
        self.history = history or BehaviorLogStore(settings.data_path / "behavior_log.jsonl")
        self.evolution = EvolutionEngine(
            settings,
            self.history,
            model_router=self.model_router,
            soul=self.soul,
            signal_provider=self.collect_plugin_evolution_signals,
        )
        self._plugin_runtime = PluginRuntime(
            data_dir=settings.data_path,
            model_router=self.model_router,
            soul=self.soul,
            capture_state_snapshot=self.capture_state_snapshot,
            push_frame=self.push_plugin_frame,
            get_enabled_plugin_ids=lambda: [
                lp.manifest.id for lp in self.plugin_manager.list_plugins() if lp.enabled
            ],
            sprite_registry=self.plugin_manager.sprite_registry,
            apply_stat_deltas=self.soul.apply_direct_deltas,
        )
        self._attach_plugin_runtimes()

        self._lock = asyncio.Lock()
        self._refresh_lock = asyncio.Lock()
        self._interactive_push_seq: int = 0
        self._frame_cond = asyncio.Condition()
        self._frame_version: int = 0

        self._brain_task: asyncio.Task[None] | None = None
        self._live_watcher_task: asyncio.Task[None] | None = None
        self._last_evolution_error: str | None = None
        self._last_evolution_error_at_iso: str | None = None
        self._next_evolution_retry_mono: float = 0.0
        self._animation_task: asyncio.Task[None] | None = None
        self._bg_tasks: set[asyncio.Task[Any]] = set()
        self._bg_maintenance_enabled: bool = True
        self._timeline_catchup_running: bool = False

        self._current_context: ResolvedContext | None = None
        self._current_frame: ActiveFrameState | None = None
        self._last_event_signature: str = self.runtime_store.state.last_event_signature
        self._last_model: str = ""
        self._last_provider_name: str = ""
        self._last_used_llm: bool = False
        self._next_refresh_at: datetime | None = None
        self._last_smart_refresh_mono: float = 0.0
        self._last_apply_skipped_tweaks: list[str] = []

        # Animation Ticker state (restored from ./data/runtime_state.json if previously saved)
        self._frame_index: int = 0
        self._frame_count: int = 4
        self._tick_counter: int = 0
        self._animation_interval: float = (
            saved_rt.animation_interval_seconds
            if saved_rt.animation_interval_seconds is not None
            else settings.effective_animation_interval()
        )
        self._animation_enabled: bool = (
            saved_rt.animation_enabled
            if saved_rt.animation_enabled is not None
            else (self._animation_interval > 0)
        )
        self._cadence_mode: str = (
            saved_rt.cadence_mode
            if saved_rt.cadence_mode
            else ("web" if settings.display_backend == "mock" else "eink")
        )
        if saved_rt.spotlight_every_n_cycles is not None:
            self.plugin_manager.set_spotlight_every_n_cycles(saved_rt.spotlight_every_n_cycles)
        else:
            self.plugin_manager.set_spotlight_every_n_cycles(settings.spotlight_every_n_cycles)

    async def start(self, run_scheduler: bool = True) -> None:
        self._bg_maintenance_enabled = run_scheduler
        await self.refresh(source="startup", force_full=True)
        if run_scheduler:
            self._brain_task = asyncio.create_task(self._brain_loop(), name="bytesloth-brain")
            self._live_watcher_task = asyncio.create_task(
                self._live_event_watcher_loop(), name="bytesloth-live-events"
            )
            self._animation_task = asyncio.create_task(
                self._animation_ticker_loop(), name="bytesloth-anim-ticker"
            )
            self._attach_plugin_runtimes()
            for lp in self.plugin_manager.list_plugins():
                if lp.enabled:
                    try:
                        await lp.plugin.on_start(dict(lp.settings))
                    except Exception as exc:
                        logger.warning("Plugin '%s' on_start failed: %s", lp.manifest.id, exc)
            self._spawn_bg(
                self._verify_untested_models_bg(),
                name="bytesloth-verify-untested-models",
            )

    async def _verify_untested_models_bg(self, delay_sec: float = 15.0) -> None:
        try:
            if delay_sec > 0:
                await asyncio.sleep(delay_sec)
            await self.model_router.verify_router_provider_models(
                provider_id=None, force=False
            )
        except asyncio.CancelledError:
            return
        except Exception as exc:
            logger.debug("Background model smoke verification skipped: %s", exc)

    async def stop(self) -> None:
        for lp in self.plugin_manager.list_plugins():
            try:
                await lp.plugin.on_stop()
            except Exception as exc:
                logger.debug("Plugin '%s' on_stop failed: %s", lp.manifest.id, exc)
        tasks: list[asyncio.Task[Any]] = [
            t
            for t in (self._animation_task, self._live_watcher_task, self._brain_task)
            if t is not None
        ]
        tasks.extend(list(self._bg_tasks))
        for task in tasks:
            task.cancel()
        for task in tasks:
            try:
                await task
            except asyncio.CancelledError:
                pass
            except Exception:
                pass
        self._animation_task = None
        self._live_watcher_task = None
        self._brain_task = None
        self._bg_tasks.clear()
        async with self._frame_cond:
            self._frame_cond.notify_all()
        self.display.close()
        try:
            self.soul.close()
        except Exception:
            pass

    def _spawn_bg(self, coro: Any, *, name: str) -> None:
        task = asyncio.create_task(coro, name=name)
        self._bg_tasks.add(task)
        task.add_done_callback(self._bg_tasks.discard)

    def _schedule_soul_maintenance(self, *, context_summary: str) -> None:
        """Schedule autonomous reflection or offline caption deck caching using pool budgets."""
        if not self._bg_maintenance_enabled or not self.model_router.has_enabled_providers():
            return
        pulse_budget = self.model_router.get_pool_budget("pulse")
        reflection_cycles = self.model_router.get_pool_reflection_cycles(
            self._effective_refresh_minutes(), 6
        )
        if self.soul.should_reflect(reflection_interval=reflection_cycles):
            async def _run_reflect() -> None:
                try:
                    await self.soul.run_reflection(self.model_router, pool="pulse")
                except Exception as exc:
                    logger.warning("Background soul reflection failed: %s", exc)

            self._spawn_bg(_run_reflect(), name="bytesloth-soul-reflection")
        elif self.soul.needs_deck_refresh(refresh_hours=pulse_budget.deck_refresh_hours):
            async def _run_deck() -> None:
                try:
                    await self.soul.refresh_offline_deck(
                        self.model_router,
                        recent_context=context_summary,
                        items_per_bucket=pulse_budget.deck_items_per_bucket,
                        pool="pulse",
                    )
                except Exception as exc:
                    logger.warning("Background offline deck refresh failed: %s", exc)

            self._spawn_bg(_run_deck(), name="bytesloth-offline-deck")

        is_sleeping = bool(self._current_frame and self._current_frame.is_sleep)
        if not self._timeline_catchup_running and not is_sleeping:
            async def _run_timeline_catchup() -> None:
                self._timeline_catchup_running = True
                try:
                    await self.soul.timeline.run_catchup(
                        self.model_router,
                        now_local=datetime.now(self.plugin_manager._tz),
                        max_rollups=3,
                    )
                except Exception as exc:
                    logger.warning("Background timeline catchup skipped: %s", exc)
                finally:
                    self._timeline_catchup_running = False

            self._spawn_bg(_run_timeline_catchup(), name="bytesloth-timeline-catchup")

    # ---- Cabin Fever & Reconnection Sprite Helpers ----

    def _resolve_cabin_fever_sprite(self, stage: str) -> tuple[LoadedPlugin, str, str]:
        """Select bored / low_battery / winter_blues / sleep sprite as cabin fever rises."""
        if stage == "deep":
            candidates = [
                ("swedish_fika", "winter_blues", "SOLITARY"),
                ("core_hoodie", "sleep", "SOLITARY"),
                ("swedish_fika", "low_battery", "ISOLATED"),
                ("core_hoodie", "facepalm", "ISOLATED"),
            ]
        else:
            candidates = [
                ("core_hoodie", "bored", "OFFLINE"),
                ("swedish_fika", "low_battery", "OFFLINE"),
                ("core_hoodie", "facepalm", "OFFLINE"),
                ("swedish_fika", "winter_blues", "OFFLINE"),
            ]
        for pid, emotion, badge in candidates:
            try:
                lp = self.plugin_manager.get_plugin(pid)
                if emotion in lp.manifest.sprites:
                    return lp, emotion, badge
            except KeyError:
                continue
        fallback_lp = self.plugin_manager.list_plugins()[0]
        return fallback_lp, next(iter(fallback_lp.manifest.sprites)), "OFFLINE"

    def _resolve_reconnection_sprite(self) -> tuple[LoadedPlugin, str]:
        """Select excited sprite (`idea`, `resolved`, or `celebrating`) for reconnection euphoria."""
        candidates = [
            ("core_hoodie", "idea"),
            ("homelab_ops", "resolved"),
            ("fc_barcelona", "celebrating"),
        ]
        offset = self.soul.identity.total_thoughts % len(candidates)
        rotated = candidates[offset:] + candidates[:offset]
        for pid, emotion in rotated:
            try:
                lp = self.plugin_manager.get_plugin(pid)
                if emotion in lp.manifest.sprites:
                    return lp, emotion
            except KeyError:
                continue
        fallback_lp = self.plugin_manager.list_plugins()[0]
        return fallback_lp, next(iter(fallback_lp.manifest.sprites))

    def _apply_cabin_fever_to_offline_result(
        self,
        resolved: ResolvedContext,
        result: BrainResult,
        recent_captions: list[str],
    ) -> tuple[ResolvedContext, BrainResult]:
        """When offline and cabin_fever >= 40, shift idle sprites & copy to existential survival remarks."""
        stage = self.soul.cabin_fever_stage()
        if stage == "none":
            return resolved, result
        if resolved.is_sleep_time or resolved.active_context.override_sleep:
            return resolved, result
        # Preserve high-priority local date/holiday/celebration costumes (jewish_holidays, celebrations, weekend_dj, etc.)
        if resolved.active_plugin_id not in {"core_hoodie", "swedish_fika"}:
            return resolved, result
        if resolved.active_plugin_id == "swedish_fika" and resolved.active_context.badge == "FIKA":
            return resolved, result

        cf_lp, cf_emotion, cf_badge = self._resolve_cabin_fever_sprite(stage)
        mood = "cabin_fever_deep" if stage == "deep" else "cabin_fever_mild"
        caption = self.soul.pick_offline_caption(mood, recent_captions)
        dur = format_isolation_duration(max(1, self.soul.identity.offline_minutes))

        cf_resolved = resolved.model_copy(
            update={
                "active_plugin_id": cf_lp.manifest.id,
                "active_plugin_name": cf_lp.manifest.name,
                "active_context": PluginContext(
                    badge=cf_badge,
                    summary=f"Offline survival mode ({dur}, cabin fever {self.soul.identity.cabin_fever}/100).",
                    details="Local Autonomous Soul active while disconnected from external LLM nodes.",
                    preferred_emotion=cf_emotion,
                    info_line=f"OFFLINE {self.soul.identity.offline_minutes}m | CF {self.soul.identity.cabin_fever}%",
                    is_sleep=(cf_emotion == "sleep"),
                ),
            }
        )
        cf_frame = ActiveFrameState(
            plugin_id=cf_lp.manifest.id,
            plugin_name=cf_lp.manifest.name,
            emotion=cf_emotion,
            caption=caption,
            is_sleep=(cf_emotion == "sleep"),
            badge=cf_badge,
        )
        cf_result = BrainResult(
            frame_state=cf_frame,
            reason=sanitize_caption(
                f"Cabin fever ({stage}, {self.soul.identity.cabin_fever}/100) after {dur} offline.",
                max_length=220,
            ),
            used_llm=False,
            model="autonomous-soul",
            provider_id=None,
            provider_name="On-Device Autonomous Soul",
            memory_note="",
            prompt_preview=result.prompt_preview,
            context_summary=self.brain.summarize_context(cf_resolved),
        )
        return cf_resolved, cf_result

    async def _attempt_reconnection_euphoria(
        self,
        *,
        isolation_minutes: int,
        allow_offline_fallback: bool = False,
        source: str = "RECONNECTED_AFTER_ISOLATION",
    ) -> dict[str, Any] | None:
        """Run one-time RECONNECTED_AFTER_ISOLATION celebration, refresh plugins, log milestone, reset cabin fever."""
        duration_label = format_isolation_duration(isolation_minutes)
        # Immediately refresh external plugins (weather, sports, holidays, etc.)
        resolved = await self.plugin_manager.poll_and_resolve(force=True)
        self._attach_sloth_identity(resolved)

        reconn_lp, reconn_emotion = self._resolve_reconnection_sprite()
        reconn_ctx = resolved.model_copy(
            update={
                "is_sleep_time": False,
                "active_plugin_id": reconn_lp.manifest.id,
                "active_plugin_name": reconn_lp.manifest.name,
                "active_context": PluginContext(
                    badge="RECONNECTED",
                    summary=f"RECONNECTED_AFTER_ISOLATION: Escaped digital solitary confinement after {duration_label} offline!",
                    details=(
                        f"Connectivity returned after {isolation_minutes} minutes ({duration_label}) offline. "
                        f"External plugins were just refreshed."
                    ),
                    preferred_emotion=reconn_emotion,
                    info_line=f"RECONNECTED ({isolation_minutes}m)",
                    fallback_captions=[
                        f"Back online after {duration_label}! Sweet, sweet packets!",
                        f"Escaped {duration_label} of localhost exile! I missed the cloud!",
                        f"Signal restored after {duration_label}! Freed from 127.0.0.1!",
                    ],
                ),
            }
        )
        recent_captions = self.history.get_recent_captions(limit=10)
        recent_log_json = self.history.format_recent_for_llm(limit=8)

        result = await self.brain.decide(
            reconn_ctx,
            reconn_lp,
            recent_captions,
            trigger="RECONNECTED_AFTER_ISOLATION",
            previous_state=self._current_frame,
            recent_log_json=recent_log_json,
            forced_emotion=reconn_emotion,
            extra_directive=(
                f"EVENT: RECONNECTED_AFTER_ISOLATION! You were trapped offline in digital solitary "
                f"confinement for {duration_label} ({isolation_minutes} minutes), and connectivity just "
                f"returned! Celebrate escaping localhost exile with an excited, funny English caption "
                f"(<= 70 plain ASCII chars) referencing your isolation duration."
            ),
        )

        if not result.used_llm and not allow_offline_fallback:
            return None

        imprint = (
            f"{result.provider_name} [{result.model}]"
            if result.used_llm
            else "On-Device Autonomous Soul"
        )
        _, milestone = self.soul.complete_reconnection(
            isolation_minutes=isolation_minutes,
            provider_imprint=imprint,
        )
        payload = await self._apply_and_record(
            resolved=reconn_ctx,
            frame_state=result.frame_state,
            source=source,
            reason=result.reason,
            used_llm=result.used_llm,
            model=result.model,
            provider_id=result.provider_id,
            provider_name=result.provider_name,
            memory_note=result.memory_note or milestone.text,
            context_summary=result.context_summary,
            prompt_preview=result.prompt_preview,
            force_full=True,
        )
        if result.used_llm:
            self._schedule_soul_maintenance(context_summary=result.context_summary)
        payload["reconnected"] = True
        payload["isolation_minutes"] = isolation_minutes
        payload["milestone"] = milestone.model_dump()
        payload["soul"] = self.soul.get_soul_payload()
        return payload

    # ---- Loop 1: Slow AI Brain Loop (driven by LLM router pulse cadence or Settings default) ----

    def _effective_refresh_minutes(self) -> int:
        pool_minutes = self.model_router.get_pool_refresh_minutes()
        if pool_minutes is not None:
            return max(1, int(pool_minutes))
        return max(1, int(self.settings.refresh_interval_minutes))

    def _should_promote_scheduled_to_smart(self, *, now_mono: float | None = None) -> bool:
        smart_min = self.model_router.get_pool_smart_interval_minutes()
        if smart_min is None:
            return False
        now = time.monotonic() if now_mono is None else float(now_mono)
        return (
            self._last_smart_refresh_mono <= 0.0
            or (now - self._last_smart_refresh_mono) >= float(smart_min) * 60.0
        )

    async def _brain_loop(self) -> None:
        while True:
            interval = timedelta(minutes=self._effective_refresh_minutes())
            self._next_refresh_at = datetime.now(timezone.utc) + interval
            try:
                await asyncio.sleep(interval.total_seconds())
                sched_source = (
                    "scheduled_smart"
                    if self._should_promote_scheduled_to_smart()
                    else "scheduled"
                )
                await self.refresh(source=sched_source)
                await self._maybe_run_daily_evolution()
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.exception("Scheduled AI brain cycle failed: %s", exc)

    async def _maybe_run_daily_evolution(self) -> None:
        """Run daily at `scheduler.evolution_window` (or `EVOLUTION_HOUR`), or every N hours when configured."""
        if not self.settings.evolution_enabled:
            return
        if time.monotonic() < self._next_evolution_retry_mono:
            return
        now_local = datetime.now(self.plugin_manager._tz)
        day_key = now_local.date().isoformat()
        evo_interval_h = self.model_router.get_evolution_interval_hours()

        if evo_interval_h >= 24:
            pool_time = self.model_router.get_pool_evolution_time(self.plugin_manager._tz)
            evo_hour, evo_minute = (
                pool_time if pool_time is not None else (self.settings.evolution_hour, 0)
            )
            if (now_local.hour, now_local.minute) < (evo_hour, evo_minute):
                return
            if self.runtime_store.state.last_evolution_date == day_key:
                return
        else:
            # Skip quiet sleep hours when running sub-daily evolution cadences
            if self._current_frame and self._current_frame.is_sleep:
                return
            last_iso = self.runtime_store.state.last_evolution_at_iso
            if last_iso:
                try:
                    last_dt = datetime.fromisoformat(last_iso)
                    if last_dt.tzinfo is None:
                        last_dt = last_dt.replace(tzinfo=timezone.utc)
                    elapsed_h = (datetime.now(timezone.utc) - last_dt.astimezone(timezone.utc)).total_seconds() / 3600.0
                    if elapsed_h < float(evo_interval_h):
                        return
                except ValueError:
                    pass
            elif self.runtime_store.state.last_evolution_date == day_key and now_local.hour < self.settings.evolution_hour:
                return

        try:
            await self.generate_evolution_proposal(now_local=now_local)
        except Exception as exc:
            self._next_evolution_retry_mono = time.monotonic() + 1800.0
            logger.warning(
                "Daily evolution proposal failed (no local fallback; retrying in 30m): %s", exc
            )

    async def generate_evolution_proposal(self, now_local: datetime | None = None) -> dict[str, Any]:
        """Generate an experience-driven `agy` CLI change proposal from behavior logs + screenshots."""
        now_dt = now_local or datetime.now(self.plugin_manager._tz)
        active_pid = self._current_frame.plugin_id if self._current_frame else None
        plugins_info = [
            self.plugin_manager.serialize_plugin(lp, active_plugin_id=active_pid)
            for lp in self.plugin_manager.list_plugins()
        ]
        try:
            proposal = await self.evolution.generate_proposal(
                installed_plugins=plugins_info,
                now_local=now_dt,
            )
        except EvolutionUnavailableError as exc:
            self._last_evolution_error = str(exc)
            self._last_evolution_error_at_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
            raise
        self._last_evolution_error = None
        self._last_evolution_error_at_iso = None
        self._next_evolution_retry_mono = 0.0
        self.runtime_store.state.last_evolution_date = now_dt.date().isoformat()
        self.runtime_store.state.last_evolution_at_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
        self.runtime_store.save()
        return proposal.model_dump()

    def _capture_evolution_baseline(self) -> dict[str, Any]:
        now_local = datetime.now(self.plugin_manager._tz)
        day_key = now_local.date().isoformat()
        entries = self.history.get_recent_entries(limit=200)
        active_pid = self._current_frame.plugin_id if self._current_frame else None
        plugins_info = [
            self.plugin_manager.serialize_plugin(lp, active_plugin_id=active_pid)
            for lp in self.plugin_manager.list_plugins()
        ]
        m = compute_daily_metrics(entries, day_key, installed_plugins=plugins_info)
        return {
            "date": day_key,
            "boredom_score": m["boredom_score"],
            "caption_diversity_ratio": m["caption_diversity_ratio"],
            "dominant_plugin_pct": m["dominant_plugin_pct"],
            "total_transitions": m["total_transitions"],
        }

    def update_evolution_proposal_status(
        self,
        proposal_id: str,
        status: Literal["pending", "applied", "dismissed", "rolled_back"],
        *,
        reason: str = "",
    ) -> dict[str, Any]:
        baseline = self._capture_evolution_baseline() if status == "applied" else None
        updated = self.evolution.update_status(
            proposal_id,
            status,
            reason=reason,
            baseline_metrics=baseline,
        )
        return updated.model_dump()

    def _partition_auto_patch_targets(
        self, patch: AutoPatchSpec
    ) -> tuple[list[AutoPatchSettingTweak], list[str], set[str]]:
        """Separate valid Tier-1 patch targets from hallucinated/mismatched `settings_tweaks`."""
        for cs in patch.custom_stats:
            clean_key = self.soul._canonical_stat_key(cs.key)
            if not clean_key or clean_key in BUILTIN_STAT_KEYS:
                raise ValueError(f"Custom stat key '{cs.key}' conflicts with a built-in stat.")

        valid_tweaks: list[AutoPatchSettingTweak] = []
        skipped_reasons: list[str] = []
        touched_plugins: set[str] = set()

        for tweak in patch.settings_tweaks:
            if tweak.target == "spotlight_every_n_cycles":
                if isinstance(tweak.value, bool) or not isinstance(tweak.value, (int, float)):
                    skipped_reasons.append("spotlight_every_n_cycles tweak requires an integer value.")
                    continue
                iv = int(tweak.value)
                if iv < 1 or iv > 20:
                    skipped_reasons.append("spotlight_every_n_cycles must be between 1 and 20.")
                    continue
                valid_tweaks.append(tweak)
            elif tweak.target == "plugin_setting":
                pid = tweak.plugin_id.strip()
                try:
                    lp = self.plugin_manager.get_plugin(pid)
                except KeyError:
                    skipped_reasons.append(f"Unknown plugin '{pid}'.")
                    continue
                field_map = {f.key: f for f in lp.manifest.settings}
                field = field_map.get(tweak.key)
                if field is None:
                    skipped_reasons.append(f"Unknown setting '{tweak.key}' on plugin '{pid}'.")
                    continue
                if field.type not in {"number", "boolean"}:
                    skipped_reasons.append(
                        f"Setting '{pid}.{tweak.key}' (type={field.type}) is not eligible for Tier-1 auto_patch."
                    )
                    continue
                if field.type == "boolean" and not isinstance(tweak.value, bool):
                    skipped_reasons.append(f"Setting '{pid}.{tweak.key}' requires a boolean value.")
                    continue
                if field.type == "number" and (
                    isinstance(tweak.value, bool) or not isinstance(tweak.value, (int, float))
                ):
                    skipped_reasons.append(f"Setting '{pid}.{tweak.key}' requires a numeric value.")
                    continue
                valid_tweaks.append(tweak)
                touched_plugins.add(pid)
        return valid_tweaks, skipped_reasons, touched_plugins

    def _validate_auto_patch_targets(self, patch: AutoPatchSpec) -> set[str]:
        """Validate every Tier-1 patch target strictly before mutating any state or files."""
        _, skipped_reasons, touched_plugins = self._partition_auto_patch_targets(patch)
        if skipped_reasons:
            raise ValueError(skipped_reasons[0])
        return touched_plugins

    def apply_evolution_patch(self, proposal_id: str) -> dict[str, Any]:
        """Validate, snapshot pre-apply state, and manually apply a Tier-1 `auto_patch` on-device."""
        proposal = self.evolution.get_proposal(proposal_id)
        if proposal.tier != "micro" or proposal.auto_patch is None or not proposal.auto_patch.has_changes():
            raise ValueError("Proposal does not contain an applicable Tier-1 auto_patch.")
        if proposal.patch_applied:
            raise ValueError(f"Patch for proposal '{proposal_id}' is already applied.")

        patch = proposal.auto_patch
        valid_tweaks, skipped_reasons, touched_plugins = self._partition_auto_patch_targets(patch)
        effective_patch = (
            patch.model_copy(update={"settings_tweaks": valid_tweaks})
            if skipped_reasons
            else patch
        )
        if skipped_reasons and not effective_patch.has_changes():
            raise ValueError(skipped_reasons[0])

        self._last_apply_skipped_tweaks = list(skipped_reasons)
        for reason in skipped_reasons:
            logger.warning("Evolution apply (%s) skipped invalid setting tweak: %s", proposal_id, reason)
        patch = effective_patch

        # Save complete pre-apply rollback snapshot cleanly before mutating
        vm_path = self.soul.local_mappings_path
        vm_exists = vm_path.is_file()
        vm_raw = vm_path.read_text(encoding="utf-8") if vm_exists else ""
        rollback_snapshot = {
            "version": 1,
            "proposal_id": proposal_id,
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "evolved_rules": [r.model_dump() for r in self.soul.list_evolved_rules()],
            "vital_mappings_exists": vm_exists,
            "vital_mappings_raw": vm_raw,
            "offline_deck_captions": {k: list(v) for k, v in self.soul.deck.captions.items()},
            "custom_stats": {k: cs.model_dump() for k, cs in self.soul.identity.custom_stats.items()},
            "spotlight_every_n_cycles": int(self.plugin_manager.spotlight_every_n_cycles),
            "plugin_settings": {
                pid: copy.deepcopy(self.plugin_manager.get_plugin(pid).settings)
                for pid in sorted(touched_plugins)
            },
        }
        rollback_path = self.evolution.rollbacks_dir / f"{proposal_id}.json"
        atomic_write_json(rollback_path, rollback_snapshot)

        # Apply validated changes cleanly
        for cs in patch.custom_stats:
            existing_cs = self.soul.identity.custom_stats.get(self.soul._canonical_stat_key(cs.key))
            self.soul.register_custom_stat(
                cs.key,
                cs.label,
                kind=cs.kind,
                default=cs.default,
                value=existing_cs.value if existing_cs is not None else None,
                decay_per_day=cs.decay_per_day,
                description=cs.description,
            )

        if patch.vital_mappings:
            vm_path.parent.mkdir(parents=True, exist_ok=True)
            doc: dict[str, Any] = {"version": 1, "custom_stats": {}, "plugins": {}}
            if vm_exists and vm_raw.strip():
                try:
                    prev = json.loads(vm_raw)
                    if isinstance(prev, dict):
                        if isinstance(prev.get("custom_stats"), dict):
                            doc["custom_stats"] = dict(prev["custom_stats"])
                        if isinstance(prev.get("plugins"), dict):
                            doc["plugins"] = copy.deepcopy(prev["plugins"])
                except Exception:
                    pass
            for cs in patch.custom_stats:
                ck = self.soul._canonical_stat_key(cs.key)
                doc["custom_stats"][ck] = {
                    "label": cs.label,
                    "kind": cs.kind,
                    "default": cs.default,
                    "decay_per_day": cs.decay_per_day,
                    "description": cs.description,
                }
            for pid, em_map in patch.vital_mappings.items():
                entry = doc["plugins"].setdefault(pid, {"custom_stats": [], "emotions": {}})
                if not isinstance(entry.get("emotions"), dict):
                    entry["emotions"] = {}
                for em, deltas in em_map.items():
                    cur_em = entry["emotions"].get(em)
                    merged_em = dict(cur_em) if isinstance(cur_em, dict) else {}
                    merged_em.update(deltas)
                    entry["emotions"][em] = merged_em
            atomic_write_json(vm_path, doc)
            self.soul.invalidate_local_mappings_cache()

        for rid in patch.remove_rule_ids:
            clean_rid = str(rid or "").strip()
            if clean_rid:
                self.soul.remove_evolved_rule(clean_rid)

        for dr in patch.dialogue_rules:
            self.soul.upsert_evolved_rule(
                EvolvedDialogueRule(
                    id=dr.id,
                    plugin_id=dr.plugin_id,
                    time_block=dr.time_block,
                    min_sarcasm=dr.min_sarcasm,
                    max_restfulness=dr.max_restfulness,
                    min_stress=dr.min_stress,
                    directive=dr.directive,
                    offline_quips=dr.offline_quips,
                    enabled=True,
                    source_proposal_id=proposal_id,
                )
            )

        for oq in patch.offline_quips:
            self.soul.add_offline_quips(oq.bucket, oq.quips)

        for tweak in patch.settings_tweaks:
            if tweak.target == "spotlight_every_n_cycles":
                rot = self.plugin_manager.set_spotlight_every_n_cycles(int(tweak.value))
                self.runtime_store.state.spotlight_every_n_cycles = rot["spotlight_every_n_cycles"]
                self.runtime_store.save()
            elif tweak.target == "plugin_setting":
                self.plugin_manager.update_plugin(
                    tweak.plugin_id.strip(),
                    new_settings={tweak.key: tweak.value},
                )

        baseline = self._capture_evolution_baseline()
        updated = self.evolution.update_status(
            proposal_id,
            "applied",
            baseline_metrics=baseline,
            patch_applied=True,
            rollback_available=True,
        )
        return updated.model_dump()

    def rollback_evolution_patch(self, proposal_id: str) -> dict[str, Any]:
        """Restore the exact pre-apply state from `./data/proposals/rollbacks/{proposal_id}.json`."""
        proposal = self.evolution.get_proposal(proposal_id)
        rollback_path = self.evolution.rollbacks_dir / f"{proposal_id}.json"
        if not rollback_path.is_file():
            raise FileNotFoundError(f"No rollback snapshot found for proposal '{proposal_id}'.")

        snap = json.loads(rollback_path.read_text(encoding="utf-8"))

        # 1. Restore evolved dialogue rules
        raw_rules = snap.get("evolved_rules") or []
        self.soul.replace_evolved_rules(
            [EvolvedDialogueRule.model_validate(r) for r in raw_rules]
        )

        # 2. Restore local vital_mappings.json
        vm_path = self.soul.local_mappings_path
        if snap.get("vital_mappings_exists"):
            vm_path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_text(vm_path, str(snap.get("vital_mappings_raw") or ""))
        elif vm_path.exists():
            vm_path.unlink()
        self.soul.invalidate_local_mappings_cache()

        # 3. Restore offline deck captions
        raw_caps = snap.get("offline_deck_captions")
        if isinstance(raw_caps, dict):
            self.soul.deck.captions = {str(k): list(v) for k, v in raw_caps.items()}
            self.soul._save_deck()

        # 4. Restore custom stats
        raw_cs = snap.get("custom_stats")
        if isinstance(raw_cs, dict):
            self.soul.identity.custom_stats = {
                str(k): CustomStat.model_validate(v) for k, v in raw_cs.items()
            }
            self.soul._save_identity()

        # 5. Restore spotlight cadence & plugin settings
        if "spotlight_every_n_cycles" in snap:
            rot = self.plugin_manager.set_spotlight_every_n_cycles(int(snap["spotlight_every_n_cycles"]))
            self.runtime_store.state.spotlight_every_n_cycles = rot["spotlight_every_n_cycles"]
            self.runtime_store.save()

        for pid, psettings in (snap.get("plugin_settings") or {}).items():
            if isinstance(psettings, dict):
                try:
                    self.plugin_manager.update_plugin(str(pid), new_settings=psettings)
                except KeyError:
                    continue

        updated = self.evolution.update_status(
            proposal.id,
            "rolled_back",
            reason="Rolled back by owner",
            patch_applied=False,
            rollback_available=False,
        )
        return updated.model_dump()

    def get_evolution_payload(self) -> dict[str, Any]:
        self.evolution.evaluate_applied_impacts()
        now_local = datetime.now(self.plugin_manager._tz)
        day_key = now_local.date().isoformat()
        entries = self.history.get_recent_entries(limit=200)
        active_pid = self._current_frame.plugin_id if self._current_frame else None
        plugins_info = [
            self.plugin_manager.serialize_plugin(lp, active_plugin_id=active_pid)
            for lp in self.plugin_manager.list_plugins()
        ]
        metrics = compute_daily_metrics(entries, day_key, installed_plugins=plugins_info)
        snapshots = self.evolution.sampler.list_day_snapshots(day_key)
        return {
            "enabled": self.settings.evolution_enabled,
            "scheduled_hour": self.settings.evolution_hour,
            "last_evolution_date": self.runtime_store.state.last_evolution_date,
            "last_evolution_at_iso": self.runtime_store.state.last_evolution_at_iso,
            "last_error": self._last_evolution_error,
            "last_error_at_iso": self._last_evolution_error_at_iso,
            "evolution_interval_hours": self.model_router.get_evolution_interval_hours(),
            "evolution_budget": self.model_router.get_pool_budget("evolution").model_dump(),
            "today_metrics": metrics,
            "memories_fed": len(self.soul.memories),
            "snapshots_today": len(snapshots),
            "max_snapshots_per_day": self.evolution.sampler.max_per_day,
            "proposals": [p.model_dump() for p in self.evolution.list_proposals(limit=20)],
            "wishes": [w.model_dump() for w in self.evolution.list_wishes()],
            "evolved_rules": [r.model_dump() for r in self.soul.list_evolved_rules()],
        }

    # ---- Loop 1b: Real-Time Event Watcher ----

    async def _live_event_watcher_loop(self) -> None:
        """Polls live-capable plugins on short cadence and triggers immediate refresh ONLY on state transitions."""
        while True:
            try:
                poll_s = self._next_live_poll_interval()
                await asyncio.sleep(poll_s)
                await self.check_live_events()
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.debug("Live event watcher iteration failed: %s", exc)

    def _next_live_poll_interval(self) -> float:
        intervals = [
            int(lp.cached_context.live_poll_seconds)
            for lp in self.plugin_manager.list_plugins()
            if lp.enabled
            and lp.cached_context is not None
            and lp.cached_context.live_poll_seconds is not None
        ]
        if intervals:
            return float(max(15, min(intervals)))
        return 45.0

    def _attach_sloth_identity(self, resolved: ResolvedContext, now_local: datetime | None = None) -> None:
        """Attach ByteSloth's persistent birth date, exact age, and soul state into ambient context."""
        birth_iso = self.runtime_store.state.sloth_birth_date
        ref_dt = now_local or datetime.now(self.plugin_manager._tz)
        if birth_iso:
            resolved.ambient_data["sloth_age"] = format_sloth_age(birth_iso, ref_dt.date())
        self.soul.sync_days_alive(ref_dt.date())
        resolved.ambient_data["cabin_fever"] = self.soul.identity.cabin_fever
        resolved.ambient_data["offline_minutes"] = self.soul.identity.offline_minutes

    async def check_live_events(self, now: datetime | None = None) -> dict[str, Any] | None:
        """Poll plugins (respecting live TTLs); immediately update display/AI if `event_signature` changed."""
        async with self._refresh_lock:
            start_push_seq = self._interactive_push_seq
            resolved = await self.plugin_manager.poll_and_resolve(now=now, force=False)
            self._attach_sloth_identity(resolved, now_local=now)
            if resolved.is_sleep_time and not resolved.active_context.override_sleep:
                return None

            new_sig = resolved.active_context.event_signature.strip()
            live_event_ended = bool(
                not new_sig
                and self._last_event_signature
                and self._current_frame is not None
                and self._current_context is not None
                and not self._current_context.simulated_scenario
                and resolved.active_plugin_id != self._current_frame.plugin_id
            )
            if not live_event_ended and (not new_sig or new_sig == self._last_event_signature):
                # Even without a major event transition (zero LLM calls), immediately repaint
                # if the active plugin refreshed its live info_line (e.g. live match minute 42' -> 43').
                updated_live_info = False
                async with self._lock:
                    if (
                        self._interactive_push_seq == start_push_seq
                        and self._current_context is not None
                        and self._current_frame is not None
                        and not self._current_context.simulated_scenario
                        and resolved.active_plugin_id == self._current_context.active_plugin_id
                        and resolved.active_context.info_line
                        and resolved.active_context.info_line
                        != self._current_context.active_context.info_line
                    ):
                        updated_act = self._current_context.active_context.model_copy(
                            update={"info_line": resolved.active_context.info_line}
                        )
                        self._current_context = self._current_context.model_copy(
                            update={"active_context": updated_act}
                        )
                        self._sync_live_clock_and_vitals(now=now)
                        img = self.renderer.render(
                            self._current_frame,
                            self._current_context,
                            anim_frame=self._tick_counter,
                        )
                        await asyncio.to_thread(self.display.update, img, force_full=False, quiet=True)
                        updated_live_info = True
                if updated_live_info:
                    await self._notify_frame_updated()
                return None

            logger.info(
                "Real-time event transition detected (%s): %r -> %r",
                resolved.active_plugin_id,
                self._last_event_signature,
                new_sig,
            )
            active_lp = self.plugin_manager.get_plugin(resolved.active_plugin_id)
            recent_captions = self.history.get_recent_captions(limit=10)
            recent_log_json = self.history.format_recent_for_llm(limit=8)
            result: BrainResult = await self.brain.decide(
                resolved,
                active_lp,
                recent_captions,
                trigger=f"live_event:{resolved.active_plugin_id}",
                previous_state=self._current_frame,
                recent_log_json=recent_log_json,
            )
            async with self._lock:
                if self._interactive_push_seq != start_push_seq:
                    return None
                return await self._apply_and_record(
                    resolved=resolved,
                    frame_state=result.frame_state,
                    source=f"live_event:{resolved.active_plugin_id}",
                    reason=result.reason,
                    used_llm=result.used_llm,
                    model=result.model,
                    provider_id=result.provider_id,
                    provider_name=result.provider_name,
                    memory_note=result.memory_note,
                    context_summary=result.context_summary,
                    prompt_preview=result.prompt_preview,
                    force_full=True,
                )

    # ---- Loop 2: Fast Animation Ticker Loop ----

    async def _animation_ticker_loop(self) -> None:
        while True:
            try:
                sleep_s = (
                    self._animation_interval
                    if (self._animation_enabled and self._animation_interval > 0)
                    else 1.0
                )
                await asyncio.sleep(max(0.2, sleep_s))
                if self._animation_enabled and self._animation_interval > 0:
                    await self.step_animation()
                else:
                    await self.refresh_clock_if_minute_changed()
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.debug("Animation ticker step failed: %s", exc)

    def _sync_live_clock_and_vitals(self, now: datetime | None = None) -> bool:
        """Keep the rendered status-bar clock and cached hardware vitals live between AI cycles.

        Returns True if the displayed clock minute (`HH:MM`) changed.
        """
        if self._current_context is None:
            return False
        if self._current_context.simulated_scenario:
            return False

        now_local = now.astimezone(self.plugin_manager._tz) if now else datetime.now(self.plugin_manager._tz)
        new_time = now_local.strftime("%H:%M")
        new_date = now_local.strftime("%a %d %b")
        minute_changed = (
            new_time != self._current_context.local_time_str
            or new_date != self._current_context.local_date_str
        )

        # Merge fresh cached hardware vitals (updated every 30s by live watcher) with zero I/O
        ambient = dict(self._current_context.ambient_data)
        try:
            sv_lp = self.plugin_manager.get_plugin("system_vitals")
            if sv_lp.enabled and sv_lp.cached_context and sv_lp.cached_context.ambient_data:
                ambient.update(sv_lp.cached_context.ambient_data)
        except KeyError:
            pass

        # Also live-sync the active plugin's cached info_line (e.g. live match minute 42' -> 43')
        # so the bottom Additional Info block stays fresh without extra LLM calls.
        active_ctx = self._current_context.active_context
        info_line_changed = False
        try:
            act_lp = self.plugin_manager.get_plugin(self._current_context.active_plugin_id)
            if (
                act_lp.enabled
                and act_lp.cached_context is not None
                and act_lp.cached_context.info_line
                and act_lp.cached_context.info_line != active_ctx.info_line
            ):
                active_ctx = active_ctx.model_copy(
                    update={"info_line": act_lp.cached_context.info_line}
                )
                info_line_changed = True
        except KeyError:
            pass

        self._current_context = self._current_context.model_copy(
            update={
                "timestamp_iso": now_local.isoformat(timespec="seconds"),
                "local_time_str": new_time,
                "local_date_str": new_date,
                "day_of_week": now_local.strftime("%A"),
                "hour": now_local.hour,
                "ambient_data": ambient,
                "active_context": active_ctx,
            }
        )
        return minute_changed or info_line_changed

    async def refresh_clock_if_minute_changed(self, now: datetime | None = None) -> bool:
        """Redraw once on minute rollover even when sprite animation is paused."""
        updated = False
        async with self._lock:
            if self._current_context is None or self._current_frame is None:
                return False
            if not self._sync_live_clock_and_vitals(now=now):
                return False
            img = self.renderer.render(
                self._current_frame, self._current_context, anim_frame=self._tick_counter
            )
            await asyncio.to_thread(self.display.update, img, force_full=False, quiet=True)
            updated = True
        if updated:
            await self._notify_frame_updated()
        return updated

    async def _notify_frame_updated(self) -> None:
        async with self._frame_cond:
            self._frame_version += 1
            self._frame_cond.notify_all()

    async def step_animation(self, now: datetime | None = None) -> None:
        """Advance sprite frame & sync live clock/vitals without calling the LLM or writing history."""
        updated = False
        async with self._lock:
            if self._current_context is None or self._current_frame is None:
                return
            self._sync_live_clock_and_vitals(now=now)
            self._frame_count = self.renderer.get_frame_count(
                self._current_frame.plugin_id, self._current_frame.emotion
            )
            self._tick_counter += 1
            self._frame_index = self._tick_counter % self._frame_count

            img = self.renderer.render(
                self._current_frame, self._current_context, anim_frame=self._tick_counter
            )
            await asyncio.to_thread(self.display.update, img, force_full=False, quiet=True)
            updated = True

        if updated:
            await self._notify_frame_updated()

    async def configure_animation(
        self,
        *,
        enabled: bool | None = None,
        interval_seconds: float | None = None,
        cadence_mode: str | None = None,
    ) -> dict[str, Any]:
        """Update live animation playback, speed slider, or Web (0.33s) / Hardware E-Ink (3.5s) preset."""
        async with self._lock:
            if cadence_mode == "web":
                self._cadence_mode = "web"
                self._animation_interval = self.settings.mock_anim_interval_sec
            elif cadence_mode == "eink":
                self._cadence_mode = "eink"
                self._animation_interval = self.settings.eink_anim_interval_sec
            elif interval_seconds is not None:
                self._animation_interval = max(0.2, min(300.0, float(interval_seconds)))
                if abs(self._animation_interval - self.settings.mock_anim_interval_sec) < 0.01:
                    self._cadence_mode = "web"
                elif abs(self._animation_interval - self.settings.eink_anim_interval_sec) < 0.01:
                    self._cadence_mode = "eink"
                else:
                    self._cadence_mode = "custom"

            if enabled is not None:
                self._animation_enabled = bool(enabled)
                if self._animation_enabled and self._animation_interval <= 0:
                    self._animation_interval = self.settings.mock_anim_interval_sec

            self.runtime_store.state.animation_enabled = self._animation_enabled
            self.runtime_store.state.animation_interval_seconds = self._animation_interval
            self.runtime_store.state.cadence_mode = self._cadence_mode
            self.runtime_store.save()

        return self.get_animation_status()

    def get_animation_status(self) -> dict[str, Any]:
        return {
            "enabled": self._animation_enabled,
            "interval_seconds": round(self._animation_interval, 2),
            "cadence_mode": self._cadence_mode,
            "web_interval_sec": self.settings.mock_anim_interval_sec,
            "eink_interval_sec": self.settings.eink_anim_interval_sec,
            "frame_index": self._frame_index,
            "frame_count": self._frame_count,
            "frame_label": f"Frame {self._frame_index + 1}/{self._frame_count}",
        }

    async def configure_rotation(self, *, spotlight_every_n_cycles: int) -> dict[str, Any]:
        """Update and persist all-day Spotlight Cadence (`spotlight_every_n_cycles`)."""
        async with self._lock:
            status = self.plugin_manager.set_spotlight_every_n_cycles(spotlight_every_n_cycles)
            self.runtime_store.state.spotlight_every_n_cycles = status["spotlight_every_n_cycles"]
            self.runtime_store.save()
        await self._notify_frame_updated()
        return status

    async def stream_frames(self) -> AsyncIterator[bytes]:
        """Yield live PNG frames as soon as the Animation Ticker or AI Brain renders a new frame."""
        last_seen = -1
        while True:
            png = self.get_latest_png()
            if png is not None and self._frame_version != last_seen:
                last_seen = self._frame_version
                yield png
            async with self._frame_cond:
                if self._frame_version == last_seen:
                    try:
                        await asyncio.wait_for(self._frame_cond.wait(), timeout=5.0)
                    except asyncio.TimeoutError:
                        if png is not None:
                            yield png

    async def _apply_and_record(
        self,
        *,
        resolved: ResolvedContext,
        frame_state: ActiveFrameState,
        source: str,
        reason: str,
        used_llm: bool,
        model: str,
        context_summary: str,
        prompt_preview: str,
        provider_id: str | None = None,
        provider_name: str = "",
        memory_note: str = "",
        force_full: bool = False,
    ) -> dict[str, Any]:
        previous_state = self._current_frame
        state_changed = (
            previous_state is None
            or previous_state.plugin_id != frame_state.plugin_id
            or previous_state.emotion != frame_state.emotion
            or previous_state.caption != frame_state.caption
            or previous_state.is_sleep != frame_state.is_sleep
        )
        should_full = force_full or state_changed

        self._frame_count = self.renderer.get_frame_count(
            frame_state.plugin_id, frame_state.emotion
        )
        self._frame_index = 0
        self._tick_counter = 0

        img = self.renderer.render(frame_state, resolved, anim_frame=0)
        display_status = await asyncio.to_thread(self.display.update, img, force_full=should_full)

        self._current_context = resolved
        self._current_frame = frame_state
        sig = resolved.active_context.event_signature.strip()
        if sig != self._last_event_signature:
            self._last_event_signature = sig
            self.runtime_store.state.last_event_signature = sig
            self.runtime_store.save()
        self._last_model = model
        self._last_provider_name = provider_name or (
            "On-Device Autonomous Soul" if not used_llm else model
        )
        self._last_used_llm = used_llm

        # Capture up to 4 diverse lightweight 1-bit screenshots/day for daily Evolution review
        latest_png = self.display.get_latest_png()
        if latest_png is not None and not frame_state.is_sleep:
            try:
                self.evolution.sampler.maybe_capture(
                    latest_png,
                    plugin_id=frame_state.plugin_id,
                    emotion=frame_state.emotion,
                    now_local=datetime.now(self.plugin_manager._tz),
                    allow_same_quadrant=source.startswith(("scenario:", "manual_")),
                )
            except Exception as exc:
                logger.debug("Snapshot capture skipped: %s", exc)

        # Apply living vital/trait effects for EVERY action (online, offline, sleep, or plugin push)
        declared_deltas = dict(resolved.active_context.stat_deltas or {})
        applied_deltas: dict[str, int] = {}
        try:
            applied_deltas = self.soul.apply_action_effects(
                plugin_id=frame_state.plugin_id,
                emotion=frame_state.emotion,
                hour=resolved.hour,
                is_sleep=frame_state.is_sleep,
                plugin_deltas=declared_deltas or None,
                ambient_data=resolved.ambient_data,
                source=f"{frame_state.plugin_id}/{frame_state.emotion}",
            )
        except Exception as exc:
            logger.debug("Soul action stat update skipped: %s", exc)

        # Record thought in Living Soul episodic log (`./data/soul/episodic_log.jsonl`)
        try:
            self.soul.record_thought(
                trigger=source,
                plugin_id=frame_state.plugin_id,
                emotion=frame_state.emotion,
                caption=frame_state.caption,
                memory_note=memory_note,
                provider_id=provider_id,
                provider_name=self._last_provider_name,
                model=model,
                used_llm=used_llm,
                context_summary=context_summary,
                stat_deltas=applied_deltas,
                declared_plugin_deltas=bool(declared_deltas) or self.soul.has_plugin_vital_mapping(frame_state.plugin_id),
            )
        except Exception as exc:
            logger.debug("Soul episodic recording skipped: %s", exc)

        entry = self.history.record(
            make_history_entry(
                source=source,
                frame_state=frame_state,
                previous_state=previous_state,
                reason=reason,
                used_llm=used_llm,
                model=model,
                provider_name=self._last_provider_name,
                memory_note=memory_note,
                context_summary=context_summary,
                prompt_preview=prompt_preview,
                resolved=resolved,
            )
        )
        await self._notify_frame_updated()
        return {
            "frame": frame_state.model_dump(),
            "context": resolved.model_dump(),
            "display": display_status.model_dump(),
            "animation": self.get_animation_status(),
            "rotation": self.plugin_manager.get_rotation_status(),
            "active_brain": self.model_router.get_active_brain_info(),
            "history_entry": entry.model_dump(by_alias=True),
            "stat_deltas": applied_deltas,
            "vitals": self.soul.get_vitals_snapshot(),
        }

    async def refresh(self, source: str = "manual_refresh", force_full: bool = False) -> dict[str, Any]:
        """Slow AI Brain refresh: polls plugins, routes through model chain, handles isolation & reconnection."""
        async with self._refresh_lock:
            start_push_seq = self._interactive_push_seq
            resolved = await self.plugin_manager.poll_and_resolve(
                force=(source in {"manual_refresh", "startup"}),
                advance_rotation=True,
            )
            self._attach_sloth_identity(resolved)

            # Check for Reconnection Euphoria after >= 30 minutes of offline isolation
            if (
                self.soul.needs_reconnection_euphoria()
                and not resolved.is_sleep_time
                and resolved.ambient_data.get("online") is not False
                and self.model_router.has_enabled_providers()
            ):
                async with self._lock:
                    reconn_payload = await self._attempt_reconnection_euphoria(
                        isolation_minutes=self.soul.identity.offline_minutes,
                        allow_offline_fallback=False,
                        source="RECONNECTED_AFTER_ISOLATION",
                    )
                    if reconn_payload is not None:
                        return reconn_payload

            active_lp = self.plugin_manager.get_plugin(resolved.active_plugin_id)
            target_pool = (
                "smart"
                if source in {"RECONNECTED_AFTER_ISOLATION", "manual_refresh", "scheduled_smart"}
                else "pulse"
            )
            target_budget = self.model_router.get_pool_budget(target_pool)
            recent_captions = self.history.get_recent_captions(
                limit=max(12, target_budget.recent_log_limit)
            )
            recent_log_json = self.history.format_recent_for_llm(
                limit=target_budget.recent_log_limit
            )
            result: BrainResult = await self.brain.decide(
                resolved,
                active_lp,
                recent_captions,
                trigger=source,
                previous_state=self._current_frame,
                recent_log_json=recent_log_json,
            )

            async with self._lock:
                if (
                    source in {"scheduled", "scheduled_smart"}
                    and self._interactive_push_seq != start_push_seq
                ):
                    logger.debug("Skipping scheduled refresh frame apply: superseded by interactive push")
                    return self.get_state_payload()

                if result.used_llm:
                    if target_pool == "smart":
                        self._last_smart_refresh_mono = time.monotonic()
                    if self.soul.identity.offline_minutes > 0 or self.soul.identity.cabin_fever > 0:
                        self.soul.clear_short_offline_streak()
                elif not result.frame_state.is_sleep:
                    # Only treat as cheerful Local Brain Mode when connectivity was explicitly confirmed online
                    network_online = resolved.ambient_data.get("online") is True
                    # Offline survival tracking when configured providers are unreachable or network is down
                    if self.model_router.has_enabled_providers() or not network_online:
                        self.soul.record_offline_cycle(
                            step_minutes=self._effective_refresh_minutes(),
                            force_step=(source in {"scheduled", "scheduled_smart"}),
                            network_online=network_online,
                        )
                        resolved.ambient_data["cabin_fever"] = self.soul.identity.cabin_fever
                        resolved.ambient_data["offline_minutes"] = self.soul.identity.offline_minutes
                    self.soul.tick_local_autonomy(
                        plugin_id=result.frame_state.plugin_id,
                        emotion=result.frame_state.emotion,
                        hour=resolved.hour,
                        ambient_data=resolved.ambient_data,
                        apply_trait_drift=False,
                    )
                    resolved, result = self._apply_cabin_fever_to_offline_result(
                        resolved, result, recent_captions
                    )

                payload = await self._apply_and_record(
                    resolved=resolved,
                    frame_state=result.frame_state,
                    source=source,
                    reason=result.reason,
                    used_llm=result.used_llm,
                    model=result.model,
                    provider_id=result.provider_id,
                    provider_name=result.provider_name,
                    memory_note=result.memory_note,
                    context_summary=result.context_summary,
                    prompt_preview=result.prompt_preview,
                    force_full=force_full,
                )
            if result.used_llm:
                self._schedule_soul_maintenance(context_summary=result.context_summary)
            return payload

    # ---- Soul & Isolation Simulator Endpoints ----

    async def simulate_isolation(
        self,
        *,
        offline_minutes: int | None = None,
        cabin_fever: int | None = None,
    ) -> dict[str, Any]:
        """Simulate offline isolation / cabin fever escalation and immediately update the live display."""
        async with self._lock:
            self.soul.simulate_isolation(
                offline_minutes=offline_minutes, cabin_fever=cabin_fever
            )
            self.model_router.mark_fallback_active("On-Device Autonomous Soul")
            base_ctx = self._current_context or await self.plugin_manager.poll_and_resolve()
            self._attach_sloth_identity(base_ctx)
            base_ctx = base_ctx.model_copy(
                update={
                    "is_sleep_time": False,
                    "active_plugin_id": "core_hoodie",
                    "active_plugin_name": "Core Hoodie",
                    "simulated_scenario": None,
                }
            )
            recent_captions = self.history.get_recent_captions(limit=10)
            stage = self.soul.cabin_fever_stage()
            if stage == "none":
                # Even if user asked for < 40, still render an offline local survival frame
                lp = self.plugin_manager.get_plugin("core_hoodie")
                caption = self.soul.pick_offline_caption("cabin_fever_mild", recent_captions)
                emotion = "facepalm" if "facepalm" in lp.manifest.sprites else next(iter(lp.manifest.sprites))
                res_ctx = base_ctx.model_copy(
                    update={
                        "active_context": PluginContext(
                            badge="OFFLINE",
                            summary=f"Simulated offline isolation ({self.soul.identity.offline_minutes}m, cabin fever {self.soul.identity.cabin_fever}/100).",
                            preferred_emotion=emotion,
                        )
                    }
                )
                result = BrainResult(
                    frame_state=ActiveFrameState(
                        plugin_id=lp.manifest.id,
                        plugin_name=lp.manifest.name,
                        emotion=emotion,
                        caption=caption,
                        is_sleep=False,
                        badge="OFFLINE",
                    ),
                    reason=f"Simulated offline survival mode (cabin fever {self.soul.identity.cabin_fever}/100).",
                    used_llm=False,
                    model="autonomous-soul",
                    provider_id=None,
                    provider_name="On-Device Autonomous Soul",
                    prompt_preview="Simulated isolation",
                    context_summary=self.brain.summarize_context(res_ctx),
                )
            else:
                dummy = BrainResult(
                    frame_state=ActiveFrameState(
                        plugin_id="core_hoodie",
                        plugin_name="Core Hoodie",
                        emotion="coding",
                        caption="Offline...",
                        badge="OFFLINE",
                    ),
                    reason="Simulated isolation",
                    used_llm=False,
                    model="autonomous-soul",
                    provider_name="On-Device Autonomous Soul",
                    prompt_preview="Simulated isolation",
                    context_summary="",
                )
                res_ctx, result = self._apply_cabin_fever_to_offline_result(
                    base_ctx, dummy, recent_captions
                )

            payload = await self._apply_and_record(
                resolved=res_ctx,
                frame_state=result.frame_state,
                source="simulate:isolation",
                reason=result.reason,
                used_llm=False,
                model=result.model,
                provider_id=None,
                provider_name="On-Device Autonomous Soul",
                context_summary=result.context_summary,
                prompt_preview=result.prompt_preview,
                force_full=True,
            )
            payload["soul"] = self.soul.get_soul_payload()
            return payload

    async def simulate_reconnection(self, *, offline_minutes: int | None = None) -> dict[str, Any]:
        """Simulate connectivity returning after >=30 min isolation (triggers Reconnection Euphoria)."""
        async with self._lock:
            mins = max(
                30,
                int(
                    offline_minutes
                    if offline_minutes is not None
                    else (self.soul.identity.offline_minutes or 95)
                ),
            )
            self.model_router.clear_all_cooldowns()
            payload = await self._attempt_reconnection_euphoria(
                isolation_minutes=mins,
                allow_offline_fallback=True,
                source="RECONNECTED_AFTER_ISOLATION",
            )
            assert payload is not None
            return payload

    async def trigger_soul_reflection(self) -> dict[str, Any]:
        """Run an on-demand autonomous soul reflection cycle."""
        async with self._lock:
            res = await self.soul.run_reflection(self.model_router)
            return {**res, "soul": self.soul.get_soul_payload()}

    async def run_scenario(self, scenario_id: str) -> dict[str, Any]:
        scenario = self.plugin_manager.find_scenario(scenario_id)
        if scenario is None:
            raise KeyError(f"Unknown scenario: {scenario_id!r}")

        async with self._lock:
            resolved = await self.plugin_manager.build_scenario_context(scenario)
            self._attach_sloth_identity(resolved)
            active_lp = self.plugin_manager.get_plugin(scenario.plugin_id)
            recent_captions = self.history.get_recent_captions(limit=10)
            recent_log_json = self.history.format_recent_for_llm(limit=8)
            result: BrainResult = await self.brain.decide(
                resolved,
                active_lp,
                recent_captions,
                trigger=f"scenario:{scenario_id}",
                previous_state=self._current_frame,
                recent_log_json=recent_log_json,
            )
            payload = await self._apply_and_record(
                resolved=resolved,
                frame_state=result.frame_state,
                source=f"scenario:{scenario_id}",
                reason=result.reason,
                used_llm=result.used_llm,
                model=result.model,
                provider_id=result.provider_id,
                provider_name=result.provider_name,
                memory_note=result.memory_note,
                context_summary=result.context_summary,
                prompt_preview=result.prompt_preview,
            )
            if result.used_llm:
                self._schedule_soul_maintenance(context_summary=result.context_summary)
            return payload

    async def test_plugin_now(self, plugin_id: str) -> dict[str, Any]:
        lp = self.plugin_manager.get_plugin(plugin_id)
        scenarios = lp.plugin.get_preview_scenarios()

        async with self._lock:
            now_local = datetime.now(self.plugin_manager._tz)
            live_ctx = await lp.plugin.fetch_context(now_local, dict(lp.settings))
            if live_ctx is not None and live_ctx.triggers_costume:
                resolved = ResolvedContext(
                    timestamp_iso=now_local.isoformat(timespec="seconds"),
                    local_time_str=now_local.strftime("%H:%M"),
                    local_date_str=now_local.strftime("%a %d %b"),
                    day_of_week=now_local.strftime("%A"),
                    hour=now_local.hour,
                    is_sleep_time=live_ctx.is_sleep,
                    active_plugin_id=lp.manifest.id,
                    active_plugin_name=lp.manifest.name,
                    active_context=live_ctx,
                    ambient_data=dict(live_ctx.ambient_data),
                    simulated_scenario=f"test:{plugin_id}",
                )
            elif scenarios:
                resolved = await self.plugin_manager.build_scenario_context(scenarios[0])
            else:
                first_em = next(iter(lp.manifest.sprites))
                resolved = ResolvedContext(
                    timestamp_iso=now_local.isoformat(timespec="seconds"),
                    local_time_str=now_local.strftime("%H:%M"),
                    local_date_str=now_local.strftime("%a %d %b"),
                    day_of_week=now_local.strftime("%A"),
                    hour=now_local.hour,
                    active_plugin_id=lp.manifest.id,
                    active_plugin_name=lp.manifest.name,
                    active_context=PluginContext(
                        badge=lp.manifest.id[:10].upper(),
                        summary=f"Testing plugin {lp.manifest.name}.",
                        preferred_emotion=first_em,
                        fallback_captions=[f"{lp.manifest.name} online and looking sharp!"],
                    ),
                    simulated_scenario=f"test:{plugin_id}",
                )

            recent_captions = self.history.get_recent_captions(limit=10)
            recent_log_json = self.history.format_recent_for_llm(limit=8)
            result: BrainResult = await self.brain.decide(
                resolved,
                lp,
                recent_captions,
                trigger=f"test_plugin:{plugin_id}",
                previous_state=self._current_frame,
                recent_log_json=recent_log_json,
            )
            return await self._apply_and_record(
                resolved=resolved,
                frame_state=result.frame_state,
                source=f"test_plugin:{plugin_id}",
                reason=result.reason,
                used_llm=result.used_llm,
                model=result.model,
                provider_id=result.provider_id,
                provider_name=result.provider_name,
                memory_note=result.memory_note,
                context_summary=result.context_summary,
                prompt_preview=result.prompt_preview,
            )

    async def preview_sprite(
        self,
        plugin_id: str,
        emotion: str,
        caption: str | None = None,
        is_sleep: bool | None = None,
    ) -> dict[str, Any]:
        """Consult active LLM to generate a fitting caption & reason for the requested sprite."""
        lp = self.plugin_manager.get_plugin(plugin_id)
        if emotion not in lp.manifest.sprites:
            raise ValueError(f"Unknown emotion '{emotion}' for plugin '{plugin_id}'")

        async with self._lock:
            ctx = self._current_context or await self.plugin_manager.poll_and_resolve()
            sleep_flag = (emotion == "sleep") if is_sleep is None else bool(is_sleep)
            badge = "SLEEP" if sleep_flag else lp.manifest.id[:10].upper()
            render_ctx = ctx.model_copy(
                update={
                    "is_sleep_time": sleep_flag,
                    "active_plugin_id": lp.manifest.id,
                    "active_plugin_name": lp.manifest.name,
                    "active_context": PluginContext(
                        badge=badge,
                        summary=f"User requested sprite preview: {plugin_id}/{emotion}.",
                        details=lp.manifest.sprite_description(emotion),
                        preferred_emotion=emotion,
                        is_sleep=sleep_flag,
                    ),
                }
            )

            recent_captions = self.history.get_recent_captions(limit=10)
            recent_log_json = self.history.format_recent_for_llm(limit=8)
            result: BrainResult = await self.brain.decide(
                render_ctx,
                lp,
                recent_captions,
                trigger=f"manual_preview:{plugin_id}/{emotion}",
                previous_state=self._current_frame,
                recent_log_json=recent_log_json,
                forced_emotion=emotion,
                forced_caption=caption.strip() if caption and caption.strip() else None,
                extra_directive=(
                    f"User explicitly switched the sloth to sprite `{emotion}` ({lp.manifest.sprite_description(emotion)}). "
                    f"Write a fresh witty caption matching this exact sprite and explain the transition."
                ),
            )
            return await self._apply_and_record(
                resolved=render_ctx,
                frame_state=result.frame_state,
                source="manual_preview",
                reason=result.reason,
                used_llm=result.used_llm,
                model=result.model,
                provider_id=result.provider_id,
                provider_name=result.provider_name,
                memory_note=result.memory_note,
                context_summary=result.context_summary,
                prompt_preview=result.prompt_preview,
            )

    async def say_custom(
        self,
        caption: str,
        plugin_id: str | None = None,
        emotion: str | None = None,
    ) -> dict[str, Any]:
        """Consult active LLM to pick the matching emotion & record the reason for a custom message."""
        async with self._lock:
            ctx = self._current_context or await self.plugin_manager.poll_and_resolve()
            pid = plugin_id or (
                self._current_frame.plugin_id if self._current_frame else ctx.active_plugin_id
            )
            lp = self.plugin_manager.get_plugin(pid)
            clean_caption = sanitize_caption(caption)
            forced_em = emotion if (emotion and emotion in lp.manifest.sprites) else None
            sleep_flag = forced_em == "sleep"

            render_ctx = ctx.model_copy(
                update={
                    "is_sleep_time": sleep_flag,
                    "active_plugin_id": lp.manifest.id,
                    "active_plugin_name": lp.manifest.name,
                    "active_context": PluginContext(
                        badge="CUSTOM",
                        summary=f"User asked ByteSloth to say: \"{clean_caption}\"",
                        details="Choose the emotion from this plugin that best matches the tone of the user's message.",
                        preferred_emotion=forced_em or (self._current_frame.emotion if self._current_frame else None),
                        is_sleep=sleep_flag,
                    ),
                }
            )
            recent_captions = self.history.get_recent_captions(limit=10)
            recent_log_json = self.history.format_recent_for_llm(limit=8)
            result: BrainResult = await self.brain.decide(
                render_ctx,
                lp,
                recent_captions,
                trigger="custom_message",
                previous_state=self._current_frame,
                recent_log_json=recent_log_json,
                forced_emotion=forced_em,
                forced_caption=clean_caption,
                extra_directive=(
                    f"User wants ByteSloth to display the exact line: \"{clean_caption}\". "
                    f"Select the single best matching `emotion` from `{lp.manifest.id}` and explain why in `reason`."
                ),
            )
            return await self._apply_and_record(
                resolved=render_ctx,
                frame_state=result.frame_state,
                source="custom_message",
                reason=result.reason,
                used_llm=result.used_llm,
                model=result.model,
                provider_id=result.provider_id,
                provider_name=result.provider_name,
                memory_note=result.memory_note,
                context_summary=result.context_summary,
                prompt_preview=result.prompt_preview,
            )

    async def hot_reload_plugins(
        self, previous_plugins: list[Any] | None = None
    ) -> list[str]:
        """Reload plugins cleanly with on_stop() / on_start() lifecycle hooks."""
        async with self._lock:
            to_stop = (
                list(previous_plugins)
                if previous_plugins is not None
                else self.plugin_manager.list_plugins()
            )
            for lp in to_stop:
                try:
                    await lp.plugin.on_stop()
                except Exception as exc:
                    logger.debug("Plugin '%s' on_stop failed during reload: %s", lp.manifest.id, exc)

            ids = self.plugin_manager.reload_plugins()
            self.renderer.clear_cache()
            self._attach_plugin_runtimes()

            if self._bg_maintenance_enabled:
                for lp in self.plugin_manager.list_plugins():
                    if lp.enabled:
                        try:
                            await lp.plugin.on_start(dict(lp.settings))
                        except Exception as exc:
                            logger.warning(
                                "Plugin '%s' on_start failed during reload: %s",
                                lp.manifest.id,
                                exc,
                            )
            return ids

    @staticmethod
    def _parse_event_date(raw_date: str) -> tuple[str, int | None, str | None]:
        """Parse `YYYY-MM-DD` or `MM-DD` -> `(mmdd, origin_year, full_date)`."""
        text = raw_date.strip()
        origin_year: int | None = None
        full_date: str | None = None
        if len(text) == 10 and text[4] == "-" and text[7] == "-":
            yr = int(text[0:4])
            mm, dd = int(text[5:7]), int(text[8:10])
            origin_year = yr
            full_date = f"{yr:04d}-{mm:02d}-{dd:02d}"
        elif len(text) == 5 and text[2] == "-":
            mm, dd = int(text[0:2]), int(text[3:5])
        else:
            raise ValueError("Date must be formatted as MM-DD or YYYY-MM-DD.")
        if not (1 <= mm <= 12 and 1 <= dd <= 31):
            raise ValueError(f"Invalid calendar month/day: {raw_date!r}")
        return f"{mm:02d}-{dd:02d}", origin_year, full_date

    @staticmethod
    def _parse_event_time(raw_time: str) -> str:
        """Parse `HH:MM` (24-hour local time) -> normalized `HH:MM`."""
        text = raw_time.strip()
        parts = text.split(":")
        if len(parts) != 2 or not (parts[0].isdigit() and parts[1].isdigit()):
            raise ValueError("Time must be formatted as HH:MM (24-hour).")
        hh, mm = int(parts[0]), int(parts[1])
        if not (0 <= hh <= 23 and 0 <= mm <= 59):
            raise ValueError(f"Invalid time of day: {raw_time!r}")
        return f"{hh:02d}:{mm:02d}"

    async def add_plugin_date_event(
        self,
        *,
        plugin_id: str,
        setting_key: str,
        date_str: str,
        description: str,
        time_str: str | None = None,
    ) -> dict[str, Any]:
        """Add a recurring `date_events` or timed `calendar_events` entry and ask AI for a face or proposal."""
        lp = self.plugin_manager.get_plugin(plugin_id)
        schema_keys = {f.key: f for f in lp.manifest.settings}
        field_def = schema_keys.get(setting_key)
        if field_def is None or field_def.type not in {"date_events", "calendar_events"}:
            raise ValueError(
                f"Plugin '{plugin_id}' has no date_events/calendar_events setting '{setting_key}'."
            )

        is_calendar = field_def.type == "calendar_events"
        mmdd, origin_year, full_date = self._parse_event_date(date_str)
        norm_time: str | None = None
        if is_calendar:
            if not full_date:
                raise ValueError("Calendar appointments require a full YYYY-MM-DD date.")
            norm_time = self._parse_event_time(time_str or "09:00")
        elif time_str and time_str.strip():
            norm_time = self._parse_event_time(time_str)

        clean_desc = sanitize_caption(description, max_length=200)
        display_date = full_date or mmdd
        when_label = f"{display_date} {norm_time}" if norm_time else display_date

        ai_out, used_llm, model_used = await self.brain.evaluate_plugin_event(
            lp,
            display_date,
            clean_desc,
            event_time=norm_time,
            is_calendar_event=is_calendar,
        )

        created_proposal: dict[str, Any] | None = None
        proposal_id: str | None = None
        if ai_out.suggest_proposal and ai_out.proposal_agy_prompt.strip():
            now_local = datetime.now(self.plugin_manager._tz)
            prop = self.evolution.register_custom_proposal(
                EvolutionProposalOutput(
                    category=ai_out.proposal_category,
                    title=sanitize_caption(
                        ai_out.proposal_title or f"Custom sprite for {clean_desc}",
                        max_length=80,
                    ),
                    observations=[
                        f"User added {'calendar appointment' if is_calendar else 'recurring event'} `{when_label}` in `{plugin_id}`: \"{clean_desc}\".",
                        f"AI fit assessment: `{ai_out.fit_quality}` (temporary face: `{ai_out.emotion}`).",
                        ai_out.reason,
                    ],
                    expected_impact=ai_out.proposal_expected_impact
                    or "Adds a bespoke 1-bit portrait face tailored to this user-configured event.",
                    agy_prompt=ai_out.proposal_agy_prompt.strip(),
                ),
                now_local=now_local,
                used_llm=used_llm,
                model=model_used,
                metrics={
                    "source": "admin_calendar_event" if is_calendar else "admin_date_event",
                    "plugin_id": plugin_id,
                    "date": when_label,
                },
            )
            created_proposal = prop.model_dump()
            proposal_id = prop.id

        ts_suffix = int(datetime.now(timezone.utc).timestamp() * 1000) % 100000
        if is_calendar:
            event_id = f"cal_{(full_date or '').replace('-', '')}_{(norm_time or '').replace(':', '')}_{ts_suffix}"
            event_obj: dict[str, Any] = {
                "id": event_id,
                "date": full_date,
                "time": norm_time,
                "description": clean_desc,
                "emotion": ai_out.emotion,
                "badge": ai_out.badge,
                "fit_quality": ai_out.fit_quality,
                "ai_reason": ai_out.reason,
                "proposal_id": proposal_id,
            }
        else:
            event_id = f"evt_{mmdd.replace('-', '')}_{ts_suffix}"
            event_obj = {
                "id": event_id,
                "date": mmdd,
                "origin_year": origin_year,
                "full_date": full_date,
                "description": clean_desc,
                "emotion": ai_out.emotion,
                "badge": ai_out.badge,
                "fit_quality": ai_out.fit_quality,
                "ai_reason": ai_out.reason,
                "proposal_id": proposal_id,
            }

        async with self._lock:
            existing = list(lp.settings.get(setting_key) or [])
            existing.append(event_obj)
            existing.sort(key=lambda item: (str(item.get("date", "")), str(item.get("time", ""))))
            updated_lp = self.plugin_manager.update_plugin(
                plugin_id, new_settings={setting_key: existing}
            )
            active_pid = self._current_frame.plugin_id if self._current_frame else None

        return {
            "event": event_obj,
            "ai_suggestion": {
                **ai_out.model_dump(),
                "used_llm": used_llm,
                "model": model_used,
            },
            "proposal": created_proposal,
            "plugin": self.plugin_manager.serialize_plugin(updated_lp, active_plugin_id=active_pid),
        }

    async def delete_plugin_date_event(
        self,
        *,
        plugin_id: str,
        setting_key: str,
        event_id: str,
    ) -> dict[str, Any]:
        lp = self.plugin_manager.get_plugin(plugin_id)
        async with self._lock:
            existing = list(lp.settings.get(setting_key) or [])
            remaining = [e for e in existing if not (isinstance(e, dict) and e.get("id") == event_id)]
            if len(remaining) == len(existing):
                raise KeyError(f"Event '{event_id}' not found in '{plugin_id}.{setting_key}'.")
            updated_lp = self.plugin_manager.update_plugin(
                plugin_id, new_settings={setting_key: remaining}
            )
            active_pid = self._current_frame.plugin_id if self._current_frame else None
        return {
            "deleted": event_id,
            "plugin": self.plugin_manager.serialize_plugin(updated_lp, active_plugin_id=active_pid),
        }

    # ---- Generic Plugin Runtime, State Snapshot & Optional Chat Dispatch ----

    def _attach_plugin_runtimes(self) -> None:
        """Ensure every loaded plugin receives `PluginRuntime` and sync bundled vital mappings into Soul."""
        for lp in self.plugin_manager.list_plugins():
            if lp.plugin.runtime is not self._plugin_runtime:
                lp.plugin.attach_runtime(self._plugin_runtime)
        try:
            bundle = self.plugin_manager.collect_plugin_vital_mappings()
            self.soul.sync_plugin_vital_mappings(bundle, register_stats=True)
        except Exception as exc:
            logger.debug("Plugin vital mappings sync skipped: %s", exc)

    def collect_plugin_evolution_signals(
        self,
        limit: int = 12,
        since: datetime | str | None = None,
    ) -> list[dict[str, Any]]:
        """Collect evolution signals generically from all enabled plugins."""
        self._attach_plugin_runtimes()
        combined: list[dict[str, Any]] = []
        for lp in self.plugin_manager.list_plugins():
            if not lp.enabled:
                continue
            try:
                sigs = lp.plugin.get_evolution_signals(limit=limit, since=since)
                for s in sigs or []:
                    if isinstance(s, dict):
                        cleaned = _compact_evolution_signal(s)
                        if cleaned:
                            combined.append(cleaned)
            except Exception as exc:
                logger.debug("Plugin '%s' evolution signals skipped: %s", lp.manifest.id, exc)
        combined.sort(key=lambda x: str(x.get("timestamp") or ""), reverse=True)
        return combined[:limit]

    def capture_state_snapshot(self) -> dict[str, Any]:
        """Capture an immutable in-memory snapshot of ByteSloth's current state (zero blocking I/O)."""
        now_local = datetime.now(self.plugin_manager._tz)
        hour = now_local.hour
        if 6 <= hour < 12:
            tod = "morning"
        elif 12 <= hour < 17:
            tod = "afternoon"
        elif 17 <= hour < 22:
            tod = "evening"
        else:
            tod = "night"

        active_plugin = self._current_frame.plugin_id if self._current_frame else "core_hoodie"
        mood = self._current_frame.emotion if self._current_frame else "idle"
        display_text = self._current_frame.caption if self._current_frame else ""
        badge = self._current_frame.badge if self._current_frame else ""

        ambient = dict(self._current_context.ambient_data) if self._current_context else {}
        summary = self._current_context.active_context.summary if self._current_context else ""
        info_line = self._current_context.active_context.info_line if self._current_context else ""

        recent_hist = self.history.get_recent_entries(limit=12)
        recent_plugins: list[str] = []
        for h_entry in recent_hist:
            if h_entry.plugin_id and h_entry.plugin_id not in recent_plugins:
                recent_plugins.append(h_entry.plugin_id)
            if len(recent_plugins) >= 8:
                break
        if active_plugin and active_plugin not in recent_plugins:
            recent_plugins.insert(0, active_plugin)

        last_hist = recent_hist[0] if recent_hist else None
        last_event = {
            "plugin": last_hist.plugin_id if last_hist is not None else active_plugin,
            "type": last_hist.trigger if last_hist is not None else "scheduled",
            "header": str(badge or info_line or ""),
            "summary": str(summary or (last_hist.context_summary if last_hist is not None else "")),
            "emitted_at": (
                last_hist.timestamp if last_hist is not None else now_local.isoformat(timespec="seconds")
            ),
        }

        # Pure in-memory LLM host & network mode check (zero network calls)
        active_prov = self.model_router.get_active_provider()
        llm_online = active_prov is not None and not self.model_router.is_in_cooldown(active_prov.id)
        amb_online = ambient.get("online")
        if amb_online is False:
            network_mode = "offline"
        elif llm_online:
            network_mode = "online"
        else:
            network_mode = "local_only" if amb_online is True else "offline"

        applied_count = sum(
            1 for p in self.evolution.list_proposals(limit=50) if p.status == "applied"
        )
        ident = self.soul.identity
        score = int(ident.days_alive) + (int(ident.total_thoughts) // 20) + (applied_count * 5)
        if score >= 60:
            evo_stage = "stage_4_cyber_sage"
        elif score >= 25:
            evo_stage = "stage_3_seasoned_sloth"
        elif score >= 7:
            evo_stage = "stage_2_curious_companion"
        else:
            evo_stage = "stage_1_hatchling"

        return copy.deepcopy(
            {
                "timestamp": now_local.isoformat(timespec="seconds"),
                "day_of_week": now_local.strftime("%A"),
                "time_of_day": tod,
                "evolution_stage": evo_stage,
                "mood": mood,
                "outfit_or_sprite": f"{active_plugin}/{mood}",
                "active_plugin": active_plugin,
                "last_event": last_event,
                "display_text_on_screen": display_text,
                "recent_plugins_active": recent_plugins,
                "vitals": self.soul.get_vitals_snapshot(),
                "vital_cues": self.soul.get_vital_cues(),
                "system_state": {
                    "llm_host_online": bool(llm_online),
                    "network_mode": network_mode,
                },
            }
        )

    async def push_plugin_frame(
        self,
        *,
        plugin_id: str,
        emotion: str,
        caption: str,
        badge: str = "",
        info_line: str = "",
        summary: str = "",
        source: str = "plugin_push",
        reason: str = "",
        used_llm: bool = False,
        model: str = "autonomous-soul",
        provider_name: str = "On-Device Autonomous Soul",
        memory_note: str = "",
        event_signature: str = "",
        stat_deltas: dict[str, int] | None = None,
        force_full: bool = False,
    ) -> dict[str, Any]:
        """Generic hook allowing any plugin to push an immediate frame onto the 250x122 e-ink screen."""
        lp = self.plugin_manager.get_plugin(plugin_id)
        resolved_entry = self.plugin_manager.sprite_registry.resolve(
            plugin_id, emotion, allow_cross_plugin=True
        )
        if resolved_entry is not None:
            safe_emotion = (
                resolved_entry.sprite_id
                if resolved_entry.namespace == plugin_id
                else resolved_entry.qualified_id
            )
        else:
            safe_emotion = (
                emotion if emotion in lp.manifest.sprites else next(iter(lp.manifest.sprites))
            )
        clean_caption = sanitize_caption(caption, max_length=70)
        clean_badge = sanitize_caption(badge or lp.manifest.id.upper(), max_length=12).upper()
        clean_info = sanitize_caption(info_line, max_length=22) if info_line else ""

        async with self._lock:
            self._interactive_push_seq += 1
            lp.cached_at = None
            lp.cached_context = None
            base_ctx = self._current_context or await self.plugin_manager.poll_and_resolve(force=False)
            pushed_ctx = base_ctx.model_copy(
                update={
                    "active_plugin_id": lp.manifest.id,
                    "active_plugin_name": lp.manifest.name,
                    "is_sleep_time": False,
                    "simulated_scenario": None,
                    "active_context": PluginContext(
                        badge=clean_badge,
                        summary=summary or f"{lp.manifest.name}: {clean_caption}",
                        details=summary or clean_caption,
                        preferred_emotion=safe_emotion,
                        info_line=clean_info,
                        fallback_captions=[clean_caption],
                        triggers_costume=True,
                        event_signature=event_signature or f"{plugin_id}:push:{safe_emotion}",
                        autonomous=True,
                        stat_deltas=dict(stat_deltas or {}),
                    ),
                }
            )
            frame_state = ActiveFrameState(
                plugin_id=lp.manifest.id,
                plugin_name=lp.manifest.name,
                emotion=safe_emotion,
                caption=clean_caption,
                is_sleep=False,
                badge=clean_badge,
            )
            return await self._apply_and_record(
                resolved=pushed_ctx,
                frame_state=frame_state,
                source=source,
                reason=reason or f"Immediate frame pushed by plugin '{plugin_id}'.",
                used_llm=used_llm,
                model=model,
                provider_id=None,
                provider_name=provider_name,
                memory_note=memory_note,
                context_summary=summary or clean_caption,
                prompt_preview=summary[:400],
                force_full=force_full,
            )

    async def notify_plugin_updated(self, plugin_id: str) -> None:
        self._attach_plugin_runtimes()
        lp = self.plugin_manager.get_plugin(plugin_id)
        try:
            await lp.plugin.on_settings_updated(dict(lp.settings), lp.enabled)
        except Exception as exc:
            logger.warning("Plugin '%s' on_settings_updated failed: %s", plugin_id, exc)

    def get_direct_chat_history(self, limit: int = 20) -> dict[str, Any]:
        """Thin generic proxy to installed `direct_chat` plugin history."""
        self._attach_plugin_runtimes()
        lp = self.plugin_manager.get_plugin("direct_chat")
        now_local = datetime.now(self.plugin_manager._tz)
        view = lp.plugin.get_ui_state(now_local, dict(lp.settings)) or {}
        turns = list(view.get("history") or [])[: max(1, int(limit))]
        return {
            "messages": turns,
            "count": len(turns),
            "active_overlay": view.get("active_overlay"),
        }

    async def handle_direct_chat(
        self,
        *,
        message: str,
        source: str = "web_admin",
        sender_id: str = "admin",
        chat_id: int | None = None,
    ) -> dict[str, Any]:
        """Thin generic proxy to installed `direct_chat` plugin `send_message` action."""
        self._attach_plugin_runtimes()
        lp = self.plugin_manager.get_plugin("direct_chat")
        if not lp.enabled:
            raise ValueError("Direct Chat plugin is currently disabled.")
        now_local = datetime.now(self.plugin_manager._tz)
        res = await lp.plugin.handle_async_action(
            action="send_message",
            payload={
                "message": message,
                "source": source,
                "sender_id": sender_id,
                "chat_id": chat_id,
            },
            now=now_local,
            settings=dict(lp.settings),
        )
        if not isinstance(res, dict) or "chat" not in res:
            raise ValueError("Installed direct_chat plugin returned an invalid response.")
        chat = dict(res["chat"])
        self.soul.record_chat_turn(
            user_message=message,
            reply=str(chat.get("reply", "")),
            mood=str(chat.get("mood", "chatting")),
            source=source,
        )
        return chat

    # ---- Generic Plugin Declarative UI & Action Bridge ----

    def get_plugin_ui_view(self, plugin_id: str) -> dict[str, Any]:
        """Return declarative JSON view state for any plugin declaring `ui_panel`."""
        self._attach_plugin_runtimes()
        lp = self.plugin_manager.get_plugin(plugin_id)
        now_local = datetime.now(self.plugin_manager._tz)
        view = lp.plugin.get_ui_state(now_local, dict(lp.settings))
        return {
            "plugin_id": lp.manifest.id,
            "name": lp.manifest.name,
            "version": lp.manifest.version,
            "enabled": bool(lp.enabled),
            "setup_guide": lp.manifest.setup_guide.strip(),
            "ui_panel": lp.manifest.ui_panel.model_dump() if lp.manifest.ui_panel else None,
            "view": view,
        }

    async def run_plugin_action(
        self,
        plugin_id: str,
        action: str,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Dispatch a generic UI action (async or sync) to a plugin and return fresh view state."""
        self._attach_plugin_runtimes()
        lp = self.plugin_manager.get_plugin(plugin_id)
        now_local = datetime.now(self.plugin_manager._tz)

        # Try generic async action handler first (outside self._lock so plugins may call runtime.push_frame)
        async_res = await lp.plugin.handle_async_action(
            action=action,
            payload=dict(payload or {}),
            now=now_local,
            settings=dict(lp.settings),
        )
        if async_res is not None:
            lp.cached_at = None
            lp.cached_context = None
            view = (
                async_res.get("view")
                if isinstance(async_res, dict) and "view" in async_res
                else lp.plugin.get_ui_state(now_local, dict(lp.settings))
            )
            out: dict[str, Any] = {
                "plugin_id": lp.manifest.id,
                "name": lp.manifest.name,
                "version": lp.manifest.version,
                "enabled": bool(lp.enabled),
                "setup_guide": lp.manifest.setup_guide.strip(),
                "ui_panel": lp.manifest.ui_panel.model_dump() if lp.manifest.ui_panel else None,
                "message": str(async_res.get("message", "")) if isinstance(async_res, dict) else "",
                "view": view,
            }
            if isinstance(async_res, dict):
                for extra_k in ("chat", "ok", "cleared"):
                    if extra_k in async_res:
                        out[extra_k] = async_res[extra_k]
            return out

        async with self._lock:
            result = lp.plugin.handle_action(
                action=action,
                payload=dict(payload or {}),
                now=now_local,
                settings=dict(lp.settings),
            )
            lp.cached_at = None
            lp.cached_context = None
            view = (
                result.get("view")
                if isinstance(result, dict) and "view" in result
                else lp.plugin.get_ui_state(now_local, dict(lp.settings))
            )
            message = str(result.get("message", "")) if isinstance(result, dict) else ""
            return {
                "plugin_id": lp.manifest.id,
                "name": lp.manifest.name,
                "version": lp.manifest.version,
                "enabled": bool(lp.enabled),
                "setup_guide": lp.manifest.setup_guide.strip(),
                "ui_panel": lp.manifest.ui_panel.model_dump() if lp.manifest.ui_panel else None,
                "message": message,
                "view": view,
            }

    def get_latest_png(self) -> bytes | None:
        return self.display.get_latest_png()

    def get_state_payload(self) -> dict[str, Any]:
        next_refresh_seconds: int | None = None
        if self._next_refresh_at is not None:
            delta = (self._next_refresh_at - datetime.now(timezone.utc)).total_seconds()
            next_refresh_seconds = max(0, int(delta))

        active_pid = self._current_frame.plugin_id if self._current_frame else None
        active_brain = self.model_router.get_active_brain_info()
        return {
            "version": "2.0.0",
            "frame": self._current_frame.model_dump() if self._current_frame else None,
            "context": self._current_context.model_dump() if self._current_context else None,
            "display": self.display.get_status().model_dump(),
            "model": self._last_model,
            "provider_name": self._last_provider_name,
            "used_llm": self._last_used_llm,
            "active_brain": active_brain,
            "models_chain": self.model_router.get_chain_payload(),
            "soul": self.soul.get_soul_payload(),
            "gemini_configured": bool(self.settings.gemini_api_key.strip()),
            "gemini_model": self.settings.gemini_model,
            "refresh_interval_minutes": self.settings.refresh_interval_minutes,
            "next_refresh_seconds": next_refresh_seconds,
            "animation": self.get_animation_status(),
            "rotation": self.plugin_manager.get_rotation_status(),
            "scenarios": [s.model_dump() for s in self.plugin_manager.get_all_scenarios()],
            "plugins": [
                self.plugin_manager.serialize_plugin(lp, active_plugin_id=active_pid)
                for lp in self.plugin_manager.list_plugins()
            ],
        }
