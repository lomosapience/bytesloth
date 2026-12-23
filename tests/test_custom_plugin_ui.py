"""Tests for generic sandboxed plugin custom_page UI assets and security containment."""

from __future__ import annotations

import shutil
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.core.plugin_manager import PluginManager
from app.core.service import ByteSlothService
from app.main import create_app

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def test_custom_plugin_ui_asset_serving_and_path_containment(tmp_path: Path) -> None:
    plugins_dir = tmp_path / "plugins"
    shutil.copytree(PROJECT_ROOT / "plugins", plugins_dir)

    pdir = plugins_dir / "demo_custom_ui"
    (pdir / "ui").mkdir(parents=True)
    (pdir / "plugin.yaml").write_text(
        "id: demo_custom_ui\n"
        "name: Demo Custom UI\n"
        "version: \"1.0.0\"\n"
        "priority: 40\n"
        "ui_panel:\n"
        "  type: custom_page\n"
        "  tab_label: Demo UI\n"
        "  entry: ui/index.html\n"
        "  height: 680\n"
        "sprites:\n"
        "  idle: Demo sloth.\n",
        encoding="utf-8",
    )
    (pdir / "provider.py").write_text(
        "from app.core.plugin_base import BasePlugin\n"
        "class Plugin(BasePlugin):\n"
        "    async def fetch_context(self, now, settings):\n"
        "        return None\n"
        "    def get_ui_state(self, now, settings):\n"
        "        return {'badge': 'OK', 'hello': 'world'}\n"
        "    def handle_action(self, action, payload, now, settings):\n"
        "        return {'message': f'ran {action}', 'view': self.get_ui_state(now, settings)}\n",
        encoding="utf-8",
    )
    (pdir / "ui" / "index.html").write_text("<h1>Custom Plugin Page</h1>", encoding="utf-8")
    (pdir / "ui" / "forbidden.py").write_text("SECRET = 1", encoding="utf-8")

    # Symlink escaping ui/ into plugin.yaml must be blocked
    escape_link = pdir / "ui" / "escape.html"
    escape_link.symlink_to(pdir / "plugin.yaml")

    settings = Settings(
        display_backend="mock",
        gemini_api_key="",
        plugins_dir=str(plugins_dir),
        data_dir=str(tmp_path / "data"),
        hub_registry_dir=str(tmp_path / "hub"),
    )
    pm = PluginManager(settings)
    pm.update_plugin("weather_outfits", enabled=False)
    pm.update_plugin("system_vitals", new_settings={"check_connectivity": False})
    pm.update_plugin("swedish_fika", new_settings={"enable_winter_blues": False})
    pm.update_plugin("jewish_holidays", new_settings={"use_live_hebcal": False})
    pm.update_plugin("biathlon", new_settings={"use_live_ical": False})

    service = ByteSlothService(settings, plugin_manager=pm)
    app = create_app(settings, service=service, run_scheduler=False)

    with TestClient(app) as client:
        # 1. Valid UI asset served with no-store + nosniff
        r_ok = client.get("/api/plugins/demo_custom_ui/ui/index.html")
        assert r_ok.status_code == 200
        assert "Custom Plugin Page" in r_ok.text
        assert r_ok.headers.get("cache-control") == "no-store"
        assert r_ok.headers.get("x-content-type-options") == "nosniff"

        # 2. Disallowed file extension (.py) rejected with 403
        r_py = client.get("/api/plugins/demo_custom_ui/ui/forbidden.py")
        assert r_py.status_code == 403

        # 3. Symlink escape outside ui/ rejected with 404
        r_sym = client.get("/api/plugins/demo_custom_ui/ui/escape.html")
        assert r_sym.status_code == 404

        # 4. Path traversal outside ui/ rejected
        r_trav = client.get("/api/plugins/demo_custom_ui/ui/..%2Fprovider.py")
        assert r_trav.status_code in {400, 404}

        # 5. View endpoint exposes custom_page spec cleanly
        r_view = client.get("/api/plugins/demo_custom_ui/view")
        assert r_view.status_code == 200
        body = r_view.json()
        assert body["ui_panel"]["type"] == "custom_page"
        assert body["ui_panel"]["entry"] == "ui/index.html"
        assert body["view"]["hello"] == "world"

        # 6. Core dashboard index and static assets set Cache-Control: no-cache
        r_idx = client.get("/")
        assert r_idx.status_code == 200
        assert r_idx.headers.get("cache-control") == "no-cache"
        r_js = client.get("/static/app.js")
        assert r_js.status_code == 200
        assert r_js.headers.get("cache-control") == "no-cache"
        assert 'msg.type === "bytesloth:copy"' in r_js.text
        assert "preventScroll: true" in r_js.text
        assert 'ta.setAttribute("readonly"' not in r_js.text
        assert "selectElementText" in r_js.text
        r_css = client.get("/static/style.css")
        assert r_css.status_code == 200
        assert r_css.headers.get("cache-control") == "no-cache"
