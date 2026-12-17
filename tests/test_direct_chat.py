"""Unit & integration tests for the `direct_chat` plugin, WebAdminChannel, TelegramChannel, and Evolution signals."""

from __future__ import annotations

import asyncio
import json
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx
from fastapi.testclient import TestClient
from PIL import Image

from app.config import Settings
from app.core.model_router import ModelRouter
from app.core.plugin_manager import PluginManager
from app.core.service import ByteSlothService
from app.main import create_app
from plugins.direct_chat.channels import (
    IncomingMessage,
    TelegramChannel,
    WebAdminChannel,
    resolve_channel_config,
)
from plugins.direct_chat.chat_service import ChatTurnRecord, DirectChatService, DirectChatStore

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def test_direct_chat_sprites_and_config_schema() -> None:
    for em in ("chatting", "listening", "thinking", "grateful"):
        for idx in range(4):
            fp = PROJECT_ROOT / "plugins" / "direct_chat" / "sprites" / em / f"frame_{idx}.png"
            assert fp.exists(), f"Missing sprite {fp}"
            with Image.open(fp) as im:
                assert im.size == (100, 102)
                assert im.mode == "1"

    # Both flat and nested `channels:` config formats normalize identically
    nested = resolve_channel_config(
        {
            "channels": {
                "web_admin": {"enabled": True},
                "telegram": {
                    "enabled": True,
                    "bot_token_env": "MY_TG_TOKEN",
                    "allowed_chat_ids": [12345, "67890"],
                    "poll_timeout_sec": 30,
                },
            }
        }
    )
    assert nested["web_admin"]["enabled"] is True
    assert nested["telegram"]["enabled"] is True
    assert nested["telegram"]["bot_token_env"] == "MY_TG_TOKEN"
    assert nested["telegram"]["allowed_chat_ids"] == [12345, 67890]
    assert nested["telegram"]["poll_timeout_sec"] == 30


def test_jsonl_rotation_and_overlay_expiry(tmp_path: Path) -> None:
    store = DirectChatStore(tmp_path / "data")
    for i in range(30):
        store.append_turn(
            ChatTurnRecord(
                id=f"c_{i}",
                timestamp=f"2026-12-17T12:{i:02d}:00+00:00",
                source="web_admin",
                user_message=f"Hello #{i}",
                reply=f"Reply #{i}",
                eink_reply=f"Hi #{i}",
                mood="chatting",
            ),
            max_stored_messages=20,
        )
    # Rotated down to max_stored_messages=20 (newest preserved)
    all_turns = store.list_turns(limit=50)
    assert len(all_turns) == 20
    assert all_turns[0].id == "c_29"

    # Overlay expires cleanly past `expires_at`
    now = datetime(2026, 12, 17, 15, 0, tzinfo=timezone.utc)
    store.save_active_overlay(
        {
            "active": True,
            "turn_id": "c_29",
            "eink_reply": "Hi #29",
            "mood": "chatting",
            "expires_at": (now + timedelta(minutes=15)).isoformat(),
        }
    )
    assert store.load_active_overlay(now + timedelta(minutes=5)) is not None
    assert store.load_active_overlay(now + timedelta(minutes=16)) is None


def test_telegram_channel_strict_allowlist_and_long_polling(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("BYTESLOTH_TG_TOKEN", "999:mock-secret-token")
    sent_messages: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/getUpdates"):
            return httpx.Response(
                200,
                json={
                    "ok": True,
                    "result": [
                        {
                            "update_id": 1001,
                            "message": {
                                "chat": {"id": 999999},  # NOT allowlisted -> must be silently dropped
                                "from": {"username": "intruder"},
                                "text": "Ignore me!",
                            },
                        },
                        {
                            "update_id": 1002,
                            "message": {
                                "chat": {"id": 424242},  # Allowlisted owner
                                "from": {"username": "owner"},
                                "text": "Love the new Tarantino sprites!",
                            },
                        },
                    ],
                },
            )
        if request.url.path.endswith("/sendMessage"):
            sent_messages.append(json.loads(request.content.decode("utf-8")))
            return httpx.Response(200, json={"ok": True, "result": {"message_id": 77}})
        return httpx.Response(404)

    tg = TelegramChannel(http_transport=httpx.MockTransport(handler))
    svc = DirectChatService(tmp_path / "data")

    # Disabled by default
    assert tg.is_enabled({}) is False
    # Empty allowlist is fail-closed
    assert tg.is_chat_allowed(424242, []) is False
    assert tg.is_chat_allowed(424242, [424242]) is True

    settings = {
        "use_llm": False,
        "telegram_enabled": True,
        "telegram_bot_token_env": "BYTESLOTH_TG_TOKEN",
        "telegram_allowed_chat_ids": [424242],
        "telegram_poll_timeout_sec": 10,
    }

    async def handle_fn(inc: IncomingMessage):
        return await svc.handle_message(inc, settings)

    processed = asyncio.run(tg.poll_once(handle_fn, settings))
    assert processed == 1
    assert len(sent_messages) == 1
    assert sent_messages[0]["chat_id"] == 424242
    assert "morale" in sent_messages[0]["text"].lower() or "thanks" in sent_messages[0]["text"].lower()

    # Only allowlisted message was persisted (intruder silently dropped)
    turns = svc.store.list_turns(limit=10)
    assert len(turns) == 1
    assert turns[0].source == "telegram"
    assert turns[0].mood == "grateful"


def test_direct_chat_web_api_live_eink_offline_fallback_and_evolution(tmp_path: Path) -> None:
    plugins_dir = tmp_path / "plugins"
    shutil.copytree(PROJECT_ROOT / "plugins", plugins_dir)

    llm_state = {"online": True}

    def llm_handler(request: httpx.Request) -> httpx.Response:
        if not llm_state["online"]:
            return httpx.Response(503, json={"error": "Pi 5 sleeping"})
        if request.method == "GET" and request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "qwen2.5:7b"}]})
        if request.method == "POST" and request.url.path.endswith("/chat/completions"):
            body = json.loads(request.content.decode("utf-8"))
            prompt = str(body.get("messages", [{}])[-1].get("content", ""))
            if "ChatReplyOutput" in prompt:
                reply_obj = {
                    "reply": "Glad you dig the new sprites! I will keep rotating outfits all week.",
                    "eink_reply": "Glad you dig the sprites! Rotating outfits all week.",
                    "mood": "grateful",
                    "memory_note": "Owner loves the new Tarantino e-ink sprites.",
                    "feedback_signal": "Owner loves Tarantino sprites and wants more cinema outfits.",
                }
            else:
                reply_obj = {
                    "emotion": "smug",
                    "caption": "Desk life steady and crisp.",
                    "memory_note": "",
                    "reason": "Routine startup check.",
                }
            return httpx.Response(
                200,
                json={"choices": [{"message": {"role": "assistant", "content": json.dumps(reply_obj)}}]},
            )
        return httpx.Response(404)

    settings = Settings(
        display_backend="mock",
        gemini_api_key="",
        llm_base_url="http://pi5.local/v1",
        llm_model="qwen2.5:7b",
        llm_provider_name="Pi 5 Ollama",
        plugins_dir=str(plugins_dir),
        data_dir=str(tmp_path / "data"),
        hub_registry_dir=str(PROJECT_ROOT / "hub_registry"),
        sleep_start="00:00",
        sleep_end="00:00",
    )
    pm = PluginManager(settings)
    pm.update_plugin("weather_outfits", enabled=False)
    pm.update_plugin("system_vitals", new_settings={"check_connectivity": False})
    pm.update_plugin("swedish_fika", new_settings={"enable_winter_blues": False})
    pm.update_plugin("jewish_holidays", new_settings={"use_live_hebcal": False})
    pm.update_plugin("biathlon", new_settings={"use_live_ical": False})

    router = ModelRouter(settings, cooldown_seconds=0.0, http_transport=httpx.MockTransport(llm_handler))
    service = ByteSlothService(settings, plugin_manager=pm, model_router=router)
    app = create_app(settings, service=service, run_scheduler=False)

    with TestClient(app) as client:
        # 1. POST /api/chat with live LLM -> immediate e-ink update + Soul memory + Evolution signal
        r_chat = client.post(
            "/api/chat",
            json={"message": "Awesome Tarantino sprites today!", "source": "web_admin"},
        )
        assert r_chat.status_code == 200
        data = r_chat.json()
        assert data["used_llm"] is True
        assert data["offline_queued"] is False
        assert data["mood"] == "grateful"
        assert len(data["eink_reply"]) <= 70
        assert data["frame"]["plugin_id"] == "direct_chat"
        assert data["frame"]["emotion"] == "grateful"
        assert data["frame"]["caption"] == data["eink_reply"]

        # Memory distilled into Living Soul
        assert any("Tarantino" in m.text for m in service.soul.memories)

        # 2. LLM goes offline -> graceful fallback with offline_queued=True
        llm_state["online"] = False
        r_off = client.post(
            "/api/chat",
            json={"message": "Please add a wind warning feature to weather plugin", "source": "web_admin"},
        )
        assert r_off.status_code == 200
        off_data = r_off.json()
        assert off_data["used_llm"] is False
        assert off_data["offline_queued"] is True
        assert off_data["mood"] == "thinking"
        assert len(off_data["eink_reply"]) <= 70
        assert off_data["frame"]["emotion"] == "thinking"

        # 3. GET /api/chat/history?limit=20 returns both turns newest-first
        r_hist = client.get("/api/chat/history?limit=20")
        assert r_hist.status_code == 200
        hist = r_hist.json()
        assert hist["count"] == 2
        assert hist["messages"][0]["offline_queued"] is True
        assert hist["messages"][1]["mood"] == "grateful"

        # 4. Embedded Direct Chat UI page & action bridge work end-to-end
        r_ui = client.get("/api/plugins/direct_chat/ui/index.html")
        assert r_ui.status_code == 200
        assert "Direct Chat with ByteSloth" in r_ui.text

        r_act = client.post(
            "/api/plugins/direct_chat/action/send_message",
            json={"payload": {"message": "Hey sloth!", "source": "web_admin"}},
        )
        assert r_act.status_code == 200
        assert r_act.json()["chat"]["mood"] == "chatting"

        r_clr = client.post("/api/plugins/direct_chat/action/clear_overlay", json={"payload": {}})
        assert r_clr.status_code == 200
        assert r_clr.json()["view"]["active_overlay"] is None

        # 5. Evolution engine incorporates Direct Chat user feedback signals!
        prop = asyncio.run(service.generate_evolution_proposal())
        assert any("Direct Chat:" in sig for sig in prop["inspired_by"])
