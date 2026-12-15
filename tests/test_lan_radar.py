"""Tests for the generic Plugin Declarative UI & Action Bridge (`/api/plugins/{id}/view` & `/action/{action}`)."""

from __future__ import annotations

import shutil
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


def _make_settings(tmp_path: Path, *, with_tracker_plugin: bool = False) -> Settings:
    repo_root = Path(__file__).resolve().parent.parent
    plugins_dst = tmp_path / "plugins"
    plugins_dst.mkdir(parents=True, exist_ok=True)
    for pid in ("core_hoodie", "system_vitals"):
        shutil.copytree(repo_root / "plugins" / pid, plugins_dst / pid)

    if with_tracker_plugin:
        plug_dir = plugins_dst / "sample_tracker"
        (plug_dir / "sprites" / "idle").mkdir(parents=True, exist_ok=True)
        (plug_dir / "plugin.yaml").write_text(
            "\n".join(
                [
                    "id: sample_tracker",
                    "name: Sample Tracker",
                    'version: "1.0.0"',
                    'setup_guide: "Run `sample-probe --install` once on host."',
                    "enabled: true",
                    "priority: 75",
                    "ttl_seconds: 60",
                    "ui_panel:",
                    "  type: two_column_tracker",
                    "  tab_label: Sample Tracker",
                    "  left_title: Discovered",
                    "  right_title: Tracked",
                    "sprites:",
                    '  idle: "Idle sloth."',
                    "settings: []",
                ]
            ),
            encoding="utf-8",
        )
        (plug_dir / "provider.py").write_text(
            '''
from __future__ import annotations
from datetime import datetime
from typing import Any
from app.core.plugin_base import BasePlugin, PluginContext

class Plugin(BasePlugin):
    def __init__(self, manifest, plugin_dir):
        super().__init__(manifest, plugin_dir)
        self.tracked = {}

    async def fetch_context(self, now: datetime, settings: dict[str, Any]) -> PluginContext | None:
        return None

    def get_ui_state(self, now: datetime, settings: dict[str, Any]) -> dict[str, Any]:
        return {
            "badge": str(len(self.tracked)),
            "status_text": "Active",
            "status_tone": "ok",
            "show_setup_guide": False,
            "left_items": [{"id": "item-1", "title": "Sensor A", "online": True}],
            "right_items": [
                {"id": k, "title": v, "online": True} for k, v in self.tracked.items()
            ],
        }

    def handle_action(self, action: str, payload: dict[str, Any], now: datetime, settings: dict[str, Any]) -> dict[str, Any]:
        if action == "track":
            item_id = str(payload.get("id") or "")
            label = str(payload.get("label") or "").strip()
            if not item_id or not label:
                raise ValueError("id and label are required")
            self.tracked[item_id] = label
            return {"message": f"Tracking {label}", "view": self.get_ui_state(now, settings)}
        if action == "untrack":
            self.tracked.pop(str(payload.get("id") or ""), None)
            return {"message": "Untracked", "view": self.get_ui_state(now, settings)}
        raise ValueError(f"Unknown action: {action}")
''',
            encoding="utf-8",
        )

    return Settings(
        gemini_api_key="",
        display_backend="mock",
        plugins_dir=str(plugins_dst),
        data_dir=str(tmp_path / "data"),
        hub_registry_dir=str(tmp_path / "hub"),
        evolution_enabled=False,
    )


def test_generic_plugin_view_and_action_errors_when_missing_or_unsupported(tmp_path: Path) -> None:
    app = create_app(_make_settings(tmp_path, with_tracker_plugin=False), run_scheduler=False)
    with TestClient(app) as client:
        assert client.get("/api/plugins/nonexistent/view").status_code == 404
        assert client.post("/api/plugins/nonexistent/action/ping", json={"payload": {}}).status_code == 404

        # Existing plugin without ui_panel returns view=None and 400 on unsupported action
        res = client.get("/api/plugins/core_hoodie/view")
        assert res.status_code == 200
        assert res.json()["ui_panel"] is None
        assert res.json()["view"] is None

        act_res = client.post("/api/plugins/core_hoodie/action/unknown", json={"payload": {}})
        assert act_res.status_code == 400


def test_generic_plugin_declarative_panel_and_action_lifecycle(tmp_path: Path) -> None:
    app = create_app(_make_settings(tmp_path, with_tracker_plugin=True), run_scheduler=False)
    with TestClient(app) as client:
        # Plugin serialization exposes both ui_panel and concise setup_guide
        plugins_payload = client.get("/api/plugins").json()["plugins"]
        meta = next(p for p in plugins_payload if p["id"] == "sample_tracker")
        assert meta["ui_panel"]["type"] == "two_column_tracker"
        assert meta["ui_panel"]["tab_label"] == "Sample Tracker"
        assert "sample-probe --install" in meta["setup_guide"]

        # GET /view returns declarative state
        view_resp = client.get("/api/plugins/sample_tracker/view")
        assert view_resp.status_code == 200
        body = view_resp.json()
        assert body["view"]["badge"] == "0"
        assert len(body["view"]["left_items"]) == 1

        # POST /action/track mutates plugin state and returns refreshed view
        track_resp = client.post(
            "/api/plugins/sample_tracker/action/track",
            json={"payload": {"id": "item-1", "label": "Living Room"}},
        )
        assert track_resp.status_code == 200
        tb = track_resp.json()
        assert tb["message"] == "Tracking Living Room"
        assert tb["view"]["badge"] == "1"
        assert tb["view"]["right_items"][0]["title"] == "Living Room"

        # POST /action/untrack removes tracked item
        untrack_resp = client.post(
            "/api/plugins/sample_tracker/action/untrack",
            json={"payload": {"id": "item-1"}},
        )
        assert untrack_resp.status_code == 200
        assert untrack_resp.json()["view"]["badge"] == "0"

        # Invalid payload returns 400 cleanly
        bad_resp = client.post(
            "/api/plugins/sample_tracker/action/track",
            json={"payload": {"id": "", "label": ""}},
        )
        assert bad_resp.status_code == 400
