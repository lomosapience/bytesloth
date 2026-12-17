"""Direct Chat plugin (`direct_chat`) — real-time two-way e-ink interaction & feedback channel."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.core.plugin_base import BasePlugin, PluginContext, Scenario

from plugins.direct_chat.channels import resolve_channel_config
from plugins.direct_chat.chat_service import DirectChatStore


class Plugin(BasePlugin):
    """Modular Direct Chat plugin backed by `DirectChatStore` and channel-agnostic adapters."""

    def __init__(self, manifest, plugin_dir: Path) -> None:
        super().__init__(manifest, plugin_dir)
        self._data_dir_override: Path | None = None

    def set_data_dir(self, path: Path) -> None:
        self._data_dir_override = Path(path)

    def _data_dir(self, settings: dict[str, Any] | None = None) -> Path:
        if settings and settings.get("data_dir"):
            return Path(str(settings["data_dir"]))
        if self._data_dir_override is not None:
            return self._data_dir_override
        app_data = Path("/app/data")
        if app_data.is_dir():
            return app_data
        return self.plugin_dir.parent.parent / "data"

    def _store(self, settings: dict[str, Any] | None = None) -> DirectChatStore:
        return DirectChatStore(self._data_dir(settings))

    async def fetch_context(
        self, now: datetime, settings: dict[str, Any]
    ) -> PluginContext | None:
        now_utc = now.astimezone(timezone.utc) if now.tzinfo else now.replace(tzinfo=timezone.utc)
        overlay = self._store(settings).load_active_overlay(now_utc=now_utc)
        if not overlay:
            return None

        mood = str(overlay.get("mood") or "chatting")
        if mood not in self.manifest.sprites:
            mood = "chatting"
        eink_reply = str(overlay.get("eink_reply") or "Heard you!")
        badge = str(overlay.get("badge") or "CHAT")[:12]
        info_line = str(overlay.get("info_line") or "DIRECT CHAT")[:22]
        sig = str(overlay.get("event_signature") or f"direct_chat:{overlay.get('turn_id', 'active')}")

        return PluginContext(
            badge=badge,
            summary=f"Direct Chat active ({overlay.get('source', 'web_admin')}): {eink_reply}",
            details=(
                f"Direct Chat reply overlay is active. MUST choose emotion='{mood}' "
                f"and keep caption crisp (<= 70 ASCII chars)."
            ),
            preferred_emotion=mood,
            info_line=info_line,
            fallback_captions=[eink_reply],
            triggers_costume=True,
            event_signature=sig,
            live_poll_seconds=15,
            autonomous=True,
        )

    def get_ui_state(self, now: datetime, settings: dict[str, Any]) -> dict[str, Any]:
        store = self._store(settings)
        now_utc = now.astimezone(timezone.utc) if now.tzinfo else now.replace(tzinfo=timezone.utc)
        overlay = store.load_active_overlay(now_utc=now_utc)
        turns = [t.model_dump() for t in store.list_turns(limit=30)]
        channels = resolve_channel_config(settings)
        return {
            "history": turns,
            "active_overlay": overlay,
            "channels": {
                "web_admin": channels["web_admin"],
                "telegram": {
                    "enabled": channels["telegram"]["enabled"],
                    "bot_token_env": channels["telegram"]["bot_token_env"],
                    "allowed_chat_count": len(channels["telegram"]["allowed_chat_ids"]),
                    "poll_timeout_sec": channels["telegram"]["poll_timeout_sec"],
                },
            },
            "settings": {
                "eink_display_duration_min": int(settings.get("eink_display_duration_min", 15)),
                "eink_max_chars": int(settings.get("eink_max_chars", 70)),
                "use_llm": bool(settings.get("use_llm", True)),
            },
        }

    def handle_action(
        self, action: str, payload: dict[str, Any], now: datetime, settings: dict[str, Any]
    ) -> dict[str, Any]:
        if action == "clear_overlay":
            self._store(settings).clear_active_overlay()
            return {"ok": True, "cleared": True}
        raise ValueError(f"Unsupported direct_chat action: {action!r}")

    def get_preview_scenarios(self) -> list[Scenario]:
        return [
            Scenario(
                id="chat_chatting",
                label="Chat: Waving Hello",
                plugin_id=self.manifest.id,
                context=PluginContext(
                    badge="CHAT",
                    summary="Direct Chat: friendly greeting from owner.",
                    details="MUST choose emotion='chatting'. Headset greeting energy.",
                    preferred_emotion="chatting",
                    info_line="YOU: Hey ByteSloth!",
                    fallback_captions=["Hey! Headset on, 1-bit pixels ready. What's on your mind?"],
                ),
            ),
            Scenario(
                id="chat_listening",
                label="Chat: Listening Closely",
                plugin_id=self.manifest.id,
                context=PluginContext(
                    badge="CHAT",
                    summary="Direct Chat: attentively listening to owner remark.",
                    details="MUST choose emotion='listening'. Ears perked up.",
                    preferred_emotion="listening",
                    info_line="YOU: Nice outfit today",
                    fallback_captions=["Ears wide open! Tell me what you think of today's vibe."],
                ),
            ),
            Scenario(
                id="chat_thinking",
                label="Chat: Thinking & Feedback",
                plugin_id=self.manifest.id,
                context=PluginContext(
                    badge="CHAT",
                    summary="Direct Chat: logging user feedback for next Evolution cycle.",
                    details="MUST choose emotion='thinking'. Thoughtful idea mode.",
                    preferred_emotion="thinking",
                    info_line="YOU: Add wind alerts?",
                    fallback_captions=["Ooh, good idea! Logging that straight into Evolution memory."],
                ),
            ),
            Scenario(
                id="chat_grateful",
                label="Chat: Grateful Thanks",
                plugin_id=self.manifest.id,
                context=PluginContext(
                    badge="CHAT",
                    summary="Direct Chat: happy thanks for positive feedback.",
                    details="MUST choose emotion='grateful'. Warm thumbs-up and heart.",
                    preferred_emotion="grateful",
                    info_line="YOU: Love the QT art!",
                    fallback_captions=["Thanks! That just boosted my desk morale to 100%!"],
                ),
            ),
        ]
