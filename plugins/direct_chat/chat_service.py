"""DirectChatStore (rotating JSONL + overlay state) and DirectChatService (LLM + offline fallback)."""

from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel

from app.core.persistence import append_jsonl_line, atomic_write_json, atomic_write_text
from app.models import sanitize_caption

from plugins.direct_chat.channels import IncomingMessage, OutgoingReply

logger = logging.getLogger(__name__)

VALID_CHAT_MOODS: tuple[str, ...] = ("chatting", "listening", "thinking", "grateful")
CHAT_LLM_TIMEOUT_SEC = 12.0

DIRECT_CHAT_SYSTEM_PROMPT = """You are ByteSloth, a witty, sarcastic-yet-cozy cyber-sloth living inside a 250x122 1-bit e-ink display on your owner's desk.
You are replying directly to a real-time chat message from your owner.

Rules:
1. Strictly English only.
2. `reply`: warm, playful, concise direct chat reply (<= 260 plain ASCII chars, no emojis). Reference your current live state/outfit/plugins if relevant.
3. `eink_reply`: ultra-crisp short version strictly <= 70 plain ASCII characters (no emojis) for the tiny 250x122 e-ink screen.
4. `mood`: choose strictly one of `chatting`, `listening`, `thinking`, `grateful`:
   - `grateful` for compliments, praise, love, or thank-yous
   - `thinking` for questions, ideas, suggestions, bug reports, or plugin/feature requests
   - `listening` for status updates, remarks about your current state/outfit, or venting
   - `chatting` for casual greetings, jokes, and playful banter
5. `memory_note`: short memorable takeaway (<= 140 ASCII chars) if the user shared a preference, fact, or inside joke; otherwise empty string "".
6. `feedback_signal`: concise evolution signal (<= 160 ASCII chars) if the user gave feedback on your behavior, outfits, sprites, or plugins (e.g. "User loves Tarantino outfits", "User wants less frequent fika"); otherwise empty string "".
"""


class ChatReplyOutput(BaseModel):
    """Structured LLM reply schema (zero defaults for Gemini Structured Outputs compatibility)."""

    reply: str
    eink_reply: str
    mood: Literal["chatting", "listening", "thinking", "grateful"]
    memory_note: str
    feedback_signal: str


class ChatTurnRecord(BaseModel):
    """Single persisted direct-chat dialog turn stored in `./data/direct_chat_history.jsonl`."""

    id: str
    timestamp: str
    source: str
    sender_id: str = "admin"
    user_message: str
    reply: str
    eink_reply: str
    mood: str = "chatting"
    memory_note: str = ""
    feedback_signal: str = ""
    offline_queued: bool = False
    used_llm: bool = False
    provider_name: str = ""
    model: str = ""
    context_plugin: str = ""
    context_emotion: str = ""


def _parse_iso(ts: str | None) -> datetime | None:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def infer_offline_chat_reply(
    message: str,
    *,
    eink_max_chars: int = 70,
    live_state: dict[str, Any] | None = None,
) -> tuple[str, str, str, str, str]:
    """Deterministic zero-LLM fallback reply + mood + feedback extraction when LLMs are unreachable."""
    clean_msg = sanitize_caption(message, max_length=240)
    low = clean_msg.lower()
    state = live_state or {}
    cur_plugin = str(state.get("plugin_id") or "core_hoodie")
    cur_emotion = str(state.get("emotion") or "idle")

    feedback_signal = ""
    memory_note = ""

    if any(k in low for k in ("love", "awesome", "great", "nice", "cool", "thank", "good job", "cute", "perfect")):
        mood = "grateful"
        reply = f"Thanks! Hearing that boosts my desk morale (currently in {cur_plugin}/{cur_emotion}). Queued for my next reflection!"
        eink = "Thanks! Morale boosted. Saved in local memory."
        feedback_signal = f"Positive user feedback during {cur_plugin}/{cur_emotion}: {clean_msg[:100]}"
        memory_note = f"Owner praised ByteSloth ({cur_plugin}/{cur_emotion}): {clean_msg[:90]}"
    elif any(k in low for k in ("stop", "less", "more", "change", "fix", "bug", "add ", "feature", "sprite", "outfit", "plugin", "too often", "boring")):
        mood = "thinking"
        reply = f"Noted for my next Evolution cycle! Saved your note locally while the LLM host naps: '{clean_msg[:110]}'."
        eink = "Got it! Logged your feedback for next evolution."
        feedback_signal = f"User behavior/plugin request: {clean_msg[:120]}"
        memory_note = f"Owner feedback for evolution: {clean_msg[:100]}"
    elif "?" in clean_msg or any(k in low for k in ("how ", "what ", "why ", "when ", "status", "vitals", "temp")):
        mood = "thinking"
        reply = f"Running on my On-Device Autonomous Soul right now ({cur_plugin}/{cur_emotion}). Your question is queued for when my LLM wakes up!"
        eink = f"Local soul active ({cur_emotion}). Queued for LLM!"
    elif any(k in low for k in ("hi", "hello", "hey", "morning", "evening", "yo ", "sup")):
        mood = "chatting"
        reply = f"Hey there! My cloud/LAN LLM is resting, so my local Autonomous Soul is waving back from {cur_plugin}!"
        eink = "Hey! Local sloth brain waving back at you."
    else:
        mood = "listening"
        reply = f"Heard you loud and clear! Stored your message locally while my LLM host is unreachable."
        eink = "Heard you! Saved locally until LLM wakes up."
        if len(clean_msg) >= 12:
            feedback_signal = f"User remark ({cur_plugin}/{cur_emotion}): {clean_msg[:110]}"

    return (
        sanitize_caption(reply, max_length=260),
        sanitize_caption(eink, max_length=max(20, min(70, int(eink_max_chars)))),
        mood,
        sanitize_caption(memory_note, max_length=140) if memory_note else "",
        sanitize_caption(feedback_signal, max_length=160) if feedback_signal else "",
    )


class DirectChatStore:
    """Rotating JSONL conversation log + active e-ink reply overlay persistence."""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = data_dir
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.history_path = self.data_dir / "direct_chat_history.jsonl"
        self.overlay_path = self.data_dir / "direct_chat_state.json"

    def list_turns(self, limit: int = 20) -> list[ChatTurnRecord]:
        """Return most recent `limit` chat turns in newest-first order."""
        if not self.history_path.exists():
            return []
        records: list[ChatTurnRecord] = []
        try:
            for line in self.history_path.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    records.append(ChatTurnRecord.model_validate_json(line))
                except Exception:
                    continue
        except Exception as exc:
            logger.warning("Failed reading %s: %s", self.history_path, exc)
            return []
        records.reverse()
        return records[: max(1, int(limit))]

    def append_turn(self, turn: ChatTurnRecord, *, max_stored_messages: int = 500) -> ChatTurnRecord:
        cap = max(20, int(max_stored_messages))
        append_jsonl_line(self.history_path, turn.model_dump_json())
        # Compact/rotate JSONL when line count grows past cap
        try:
            lines = [ln for ln in self.history_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
            if len(lines) > cap:
                trimmed = lines[-cap:]
                atomic_write_text(self.history_path, "\n".join(trimmed) + "\n")
        except Exception as exc:
            logger.warning("Failed rotating %s: %s", self.history_path, exc)
        return turn

    def save_active_overlay(self, overlay: dict[str, Any]) -> None:
        atomic_write_json(self.overlay_path, overlay)

    def clear_active_overlay(self) -> None:
        atomic_write_json(self.overlay_path, {"active": False, "expires_at": None})

    def load_active_overlay(self, now_utc: datetime | None = None) -> dict[str, Any] | None:
        if not self.overlay_path.exists():
            return None
        try:
            raw = json.loads(self.overlay_path.read_text(encoding="utf-8"))
        except Exception:
            return None
        if not isinstance(raw, dict) or not raw.get("active"):
            return None
        exp = _parse_iso(raw.get("expires_at"))
        ref = now_utc or datetime.now(timezone.utc)
        if ref.tzinfo is None:
            ref = ref.replace(tzinfo=timezone.utc)
        if exp is None or ref >= exp:
            return None
        return raw

    def get_recent_evolution_signals(self, limit: int = 12) -> list[dict[str, Any]]:
        """Extract recent user dialogs & feedback signals to directly guide Evolution proposals."""
        turns = self.list_turns(limit=max(limit * 2, 20))
        signals: list[dict[str, Any]] = []
        for t in turns:
            entry: dict[str, Any] = {
                "timestamp": t.timestamp,
                "source": t.source,
                "user_message": t.user_message[:160],
                "mood": t.mood,
                "context": f"{t.context_plugin}/{t.context_emotion}".strip("/"),
            }
            if t.feedback_signal:
                entry["feedback_signal"] = t.feedback_signal
            if t.offline_queued:
                entry["offline_queued"] = True
            signals.append(entry)
            if len(signals) >= limit:
                break
        return signals


class DirectChatService:
    """Channel-agnostic Direct Chat brain handling Web Admin, Telegram, or future adapters."""

    def __init__(self, data_dir: Path) -> None:
        self.store = DirectChatStore(data_dir)

    async def handle_message(
        self,
        incoming: IncomingMessage,
        settings: dict[str, Any],
        *,
        model_router: Any = None,
        soul: Any = None,
        live_state: dict[str, Any] | None = None,
        active_plugins: list[str] | None = None,
        now_utc: datetime | None = None,
    ) -> OutgoingReply:
        now = now_utc or datetime.now(timezone.utc)
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)

        max_hist = max(1, min(20, int(settings.get("max_history_context", 6))))
        max_stored = max(20, int(settings.get("max_stored_messages", 500)))
        display_min = max(1, min(180, int(settings.get("eink_display_duration_min", 15))))
        eink_max = max(20, min(70, int(settings.get("eink_max_chars", 70))))
        use_llm = bool(settings.get("use_llm", True))

        recent_turns = list(reversed(self.store.list_turns(limit=max_hist)))
        history_ctx = [
            {
                "time": t.timestamp,
                "source": t.source,
                "user": t.user_message,
                "sloth": t.reply,
                "mood": t.mood,
            }
            for t in recent_turns
        ]
        state_obj = live_state or {}

        used_llm = False
        offline_queued = False
        provider_name = "On-Device Autonomous Soul"
        model_name = "autonomous-soul"
        reply_text = ""
        eink_reply = ""
        mood = "chatting"
        memory_note = ""
        feedback_signal = ""

        if use_llm and model_router is not None and model_router.has_enabled_providers():
            soul_ctx = soul.format_soul_context_for_prompt(memory_limit=6) if soul is not None else {}
            prompt = (
                f"Current ByteSloth Live State:\n{json.dumps(state_obj, ensure_ascii=True)}\n"
                f"Enabled Plugins: {json.dumps((active_plugins or [])[:16], ensure_ascii=True)}\n"
                f"Living Soul Snapshot:\n{json.dumps(soul_ctx, ensure_ascii=True)}\n"
                f"Recent Direct Chat History (oldest to newest):\n{json.dumps(history_ctx, ensure_ascii=True)}\n\n"
                f"New Incoming Message (via {incoming.source}):\n{incoming.message}\n\n"
                f"Respond with JSON matching ChatReplyOutput (`reply`, `eink_reply` <= {eink_max} ASCII chars, "
                f"`mood`, `memory_note`, `feedback_signal`)."
            )
            try:
                res = await model_router.generate_structured(
                    ChatReplyOutput,
                    system_instruction=DIRECT_CHAT_SYSTEM_PROMPT,
                    user_prompt=prompt,
                    temperature=0.8,
                    max_output_tokens=360,
                    timeout_override=CHAT_LLM_TIMEOUT_SEC,
                )
            except Exception as exc:
                logger.warning("DirectChatService LLM call failed: %s", exc)
                res = None

            if res is not None and res.parsed is not None:
                parsed: ChatReplyOutput = res.parsed
                used_llm = True
                provider_name = res.provider_name
                model_name = res.model
                reply_text = sanitize_caption(parsed.reply, max_length=280)
                eink_reply = sanitize_caption(parsed.eink_reply or parsed.reply, max_length=eink_max)
                mood = parsed.mood if parsed.mood in VALID_CHAT_MOODS else "chatting"
                memory_note = sanitize_caption(parsed.memory_note, max_length=140) if parsed.memory_note.strip() else ""
                feedback_signal = (
                    sanitize_caption(parsed.feedback_signal, max_length=160)
                    if parsed.feedback_signal.strip()
                    else ""
                )

        if not used_llm:
            offline_queued = True
            reply_text, eink_reply, mood, memory_note, feedback_signal = infer_offline_chat_reply(
                incoming.message,
                eink_max_chars=eink_max,
                live_state=state_obj,
            )

        turn_id = f"chat_{uuid.uuid4().hex[:10]}"
        ts_iso = now.isoformat(timespec="seconds")

        turn = ChatTurnRecord(
            id=turn_id,
            timestamp=ts_iso,
            source=incoming.source,
            sender_id=incoming.sender_id,
            user_message=sanitize_caption(incoming.message, max_length=600),
            reply=reply_text,
            eink_reply=eink_reply,
            mood=mood,
            memory_note=memory_note,
            feedback_signal=feedback_signal,
            offline_queued=offline_queued,
            used_llm=used_llm,
            provider_name=provider_name,
            model=model_name,
            context_plugin=str(state_obj.get("plugin_id") or ""),
            context_emotion=str(state_obj.get("emotion") or ""),
        )
        self.store.append_turn(turn, max_stored_messages=max_stored)

        # Save active e-ink overlay state so `direct_chat` holds the reply cleanly for `display_min` minutes
        expires_at = (now + timedelta(minutes=display_min)).isoformat(timespec="seconds")
        badge = "TG CHAT" if incoming.source == "telegram" else "CHAT"
        info_line = sanitize_caption(
            f"{'TG' if incoming.source == 'telegram' else 'YOU'}: {incoming.message}",
            max_length=22,
        )
        self.store.save_active_overlay(
            {
                "active": True,
                "turn_id": turn_id,
                "source": incoming.source,
                "badge": badge,
                "mood": mood,
                "eink_reply": eink_reply,
                "reply": reply_text,
                "info_line": info_line,
                "created_at": ts_iso,
                "expires_at": expires_at,
                "event_signature": f"direct_chat:{turn_id}",
            }
        )

        # Feed distilled memory & positive social morale directly into ByteSloth's Living Soul
        if soul is not None:
            if memory_note:
                try:
                    soul.add_memory(
                        memory_note,
                        category="user_chat",
                        source="user",
                        provider_imprint=f"{provider_name} [{model_name}]" if used_llm else "Direct Chat",
                    )
                except Exception as exc:
                    logger.debug("DirectChat soul memory save skipped: %s", exc)
            try:
                soul.identity.morale = min(100, int(soul.identity.morale) + (4 if mood == "grateful" else 2))
                soul.identity.curiosity = min(100, int(soul.identity.curiosity) + 1)
                soul._save_identity()
            except Exception:
                pass

        return OutgoingReply(
            id=turn_id,
            reply=reply_text,
            eink_reply=eink_reply,
            mood=mood,
            memory_note=memory_note,
            feedback_signal=feedback_signal,
            offline_queued=offline_queued,
            used_llm=used_llm,
            provider_name=provider_name,
            model=model_name,
            source=incoming.source,
            timestamp=ts_iso,
        )
