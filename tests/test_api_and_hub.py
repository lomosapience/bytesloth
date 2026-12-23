"""Integration tests for FastAPI endpoints, Dashboard tabs, and Plugin Hub hot-reload/.zip install."""

from __future__ import annotations

import json
import shutil
import zipfile
from io import BytesIO
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image

from app.config import Settings
from app.core.plugin_manager import PluginManager
from app.core.service import ByteSlothService
from app.main import create_app

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _make_hub_zip(plugin_id: str, name: str, scenario_id: str, emotion: str, setting_key: str) -> bytes:
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            f"{plugin_id}/plugin.yaml",
            f"id: {plugin_id}\n"
            f"name: {name}\n"
            "version: \"1.0.0\"\n"
            "priority: 85\n"
            "sprites:\n"
            f"  {emotion}: Test sprite.\n"
            "settings:\n"
            f"  - key: {setting_key}\n"
            "    label: Test Setting\n"
            "    type: string\n"
            "    default: \"\"\n",
        )
        zf.writestr(
            f"{plugin_id}/provider.py",
            "from app.core.plugin_base import BasePlugin, PluginContext, Scenario\n"
            "class Plugin(BasePlugin):\n"
            "    async def fetch_context(self, now, settings):\n"
            "        return None\n"
            "    def get_preview_scenarios(self):\n"
            "        return [Scenario(\n"
            f"            id='{scenario_id}',\n"
            "            label='Test Scenario',\n"
            "            plugin_id=self.manifest.id,\n"
            f"            context=PluginContext(badge='TEST', summary='Simulated', preferred_emotion='{emotion}', fallback_captions=['Test OK']),\n"
            "        )]\n",
        )
    return buf.getvalue()


def test_api_dashboard_and_plugin_hub_install(tmp_path: Path) -> None:
    plugins_dir = tmp_path / "plugins"
    shutil.copytree(PROJECT_ROOT / "plugins", plugins_dir)

    hub_dir = tmp_path / "hub_registry"
    hub_dir.mkdir()
    docker_zip = _make_hub_zip("docker_health_monitor", "Docker & HTTP Health Monitor", "docker_service_down", "alert_down", "endpoints")
    sl_zip = _make_hub_zip("stockholm_transit_alert", "Stockholm SL Transit Alert", "sl_delay", "alert", "line_filter")
    (hub_dir / "docker_health_monitor.zip").write_bytes(docker_zip)
    (hub_dir / "stockholm_transit_alert.zip").write_bytes(sl_zip)
    (hub_dir / "catalog.json").write_text(
        json.dumps(
            {
                "plugins": [
                    {"id": "docker_health_monitor", "name": "Docker & HTTP Health Monitor", "version": "1.0.0", "priority": 90, "package": "docker_health_monitor.zip", "description": "Test docker monitor"},
                    {"id": "stockholm_transit_alert", "name": "Stockholm SL Transit Alert", "version": "1.0.0", "priority": 82, "package": "stockholm_transit_alert.zip", "description": "Test transit"},
                ]
            }
        ),
        encoding="utf-8",
    )

    settings = Settings(
        display_backend="mock",
        gemini_api_key="",
        plugins_dir=str(plugins_dir),
        data_dir=str(tmp_path / "data"),
        hub_registry_dir=str(hub_dir),
        full_refresh_every=3,
    )
    pm = PluginManager(settings)
    # Disable external HTTP / TCP probes during fast offline test
    pm.update_plugin("weather_outfits", enabled=False)
    pm.update_plugin("system_vitals", new_settings={"check_connectivity": False})
    pm.update_plugin("swedish_fika", new_settings={"enable_winter_blues": False})

    service = ByteSlothService(settings, plugin_manager=pm)
    app = create_app(settings, service=service, run_scheduler=False)

    with TestClient(app) as client:
        # 1. Dashboard & Health
        r_home = client.get("/")
        assert r_home.status_code == 200
        assert "Plugin Hub" in r_home.text
        assert "Force-Preview Sprite" not in r_home.text
        assert "Custom Caption" not in r_home.text
        assert 'id="plugin-select"' not in r_home.text
        assert 'id="custom-message-form"' not in r_home.text
        assert '<details class="card soul-section-card history-card" id="behavior-log-section">' in r_home.text
        assert 'id="history-count-tag"' in r_home.text
        assert 'id="btn-reload-history"' in r_home.text

        r_health = client.get("/health")
        assert r_health.status_code == 200
        assert r_health.json()["plugins_loaded"] == 10

        # 2. Live 250x122 1-bit PNG
        r_png = client.get("/api/frame.png")
        assert r_png.status_code == 200
        img = Image.open(BytesIO(r_png.content))
        assert img.size == (250, 122)
        assert img.mode == "1"

        # 3. Preview sprite & custom message
        r_prev = client.post(
            "/api/preview",
            json={"plugin_id": "celebrations", "emotion": "wife_birthday"},
        )
        assert r_prev.status_code == 200
        assert r_prev.json()["frame"]["plugin_id"] == "celebrations"

        r_say = client.post("/api/say", json={"caption": "Plugin Hub online!"})
        assert r_say.status_code == 200
        assert r_say.json()["frame"]["caption"] == "Plugin Hub online!"

        # 4. List Hub Registry & one-click install docker_health_monitor without restarting!
        r_hub = client.get("/api/hub")
        assert r_hub.status_code == 200
        pkg_ids = {p["id"] for p in r_hub.json()["packages"]}
        assert "docker_health_monitor" in pkg_ids
        assert "stockholm_transit_alert" in pkg_ids

        r_install = client.post("/api/hub/install/docker_health_monitor")
        assert r_install.status_code == 200
        assert r_install.json()["installed"] == "docker_health_monitor"
        assert (tmp_path / "data" / "plugins" / "docker_health_monitor" / "plugin.yaml").exists()
        assert not (plugins_dir / "docker_health_monitor").exists()

        # Newly installed plugin's scenario is immediately runnable!
        r_sim = client.post("/api/simulate/docker_service_down")
        assert r_sim.status_code == 200
        assert r_sim.json()["frame"]["plugin_id"] == "docker_health_monitor"
        assert r_sim.json()["frame"]["emotion"] == "alert_down"

        # 5. Upload .zip directly via /api/hub/upload
        sl_zip_bytes = (hub_dir / "stockholm_transit_alert.zip").read_bytes()
        r_upload = client.post(
            "/api/hub/upload",
            files={"file": ("stockholm_transit_alert.zip", sl_zip_bytes, "application/zip")},
        )
        assert r_upload.status_code == 200
        assert r_upload.json()["installed"] == "stockholm_transit_alert"

        # 6. Test Now & Inline settings update
        r_patch = client.patch(
            "/api/plugins/stockholm_transit_alert",
            json={"enabled": True, "settings": {"line_filter": "14"}},
        )
        assert r_patch.status_code == 200
        assert r_patch.json()["plugin"]["settings"]["line_filter"] == "14"

        r_test_now = client.post("/api/plugins/stockholm_transit_alert/test")
        assert r_test_now.status_code == 200
        assert r_test_now.json()["frame"]["plugin_id"] == "stockholm_transit_alert"

        # 7. Behavior log persisted in AI-native JSONL (`behavior_log.jsonl`) & served via /api/behavior-log
        r_hist = client.get("/api/history?limit=15")
        assert r_hist.status_code == 200
        hist_items = r_hist.json()["items"]
        hist_count_before = len(hist_items)
        assert hist_count_before >= 5
        assert hist_items[0]["reason"]
        assert hist_items[0]["transition"]["to"]["plugin_id"] == hist_items[0]["plugin_id"]

        r_jsonl = client.get("/api/behavior-log")
        assert r_jsonl.status_code == 200
        assert "application/x-ndjson" in r_jsonl.headers["content-type"]
        assert len([l for l in r_jsonl.text.splitlines() if l.strip()]) == hist_count_before

        # 8. Animation cadence controls (Web 0.33s vs Hardware E-Ink 3.5s + custom slider)
        r_eink = client.post("/api/animation", json={"enabled": True, "cadence_mode": "eink"})
        assert r_eink.status_code == 200
        assert r_eink.json()["cadence_mode"] == "eink"
        assert r_eink.json()["interval_seconds"] == 3.5

        r_web = client.post("/api/animation", json={"enabled": True, "cadence_mode": "web"})
        assert r_web.status_code == 200
        assert r_web.json()["cadence_mode"] == "web"
        assert r_web.json()["interval_seconds"] == 0.33

        r_custom = client.post("/api/animation", json={"enabled": True, "interval_seconds": 1.25})
        assert r_custom.status_code == 200
        assert r_custom.json()["cadence_mode"] == "custom"
        assert r_custom.json()["interval_seconds"] == 1.25

        # 9. Animation ticker advances frame without spamming history.json
        import asyncio
        asyncio.run(service.step_animation())
        r_anim_status = client.get("/api/animation")
        assert r_anim_status.status_code == 200
        assert r_anim_status.json()["frame_index"] == 1
        assert r_anim_status.json()["frame_count"] >= 2
        assert len(client.get("/api/history?limit=15").json()["items"]) == hist_count_before

        # 10. Live MJPEG stream yields valid multipart PNG frame
        with client.stream("GET", "/api/screen/stream") as resp:
            assert resp.status_code == 200
            assert "multipart/x-mixed-replace" in resp.headers["content-type"]
            chunk = next(resp.iter_bytes())
            assert b"--frame" in chunk
            assert b"Content-Type: image/png" in chunk

        # 11. Generic Admin Date Events: add birthday (AI picks face) + add exotic occasion (AI creates proposal) + delete
        r_bday = client.post(
            "/api/plugins/celebrations/events",
            json={"date": "2026-09-22", "description": "My wife's birthday with roses and dinner"},
        )
        assert r_bday.status_code == 200
        bday_data = r_bday.json()
        assert bday_data["event"]["date"] == "09-22"
        assert bday_data["event"]["emotion"] == "wife_birthday"
        assert bday_data["proposal"] is None

        r_hal = client.post(
            "/api/plugins/celebrations/events",
            json={"date": "10-31", "description": "Spooky Halloween pumpkin costume night"},
        )
        assert r_hal.status_code == 200
        hal_data = r_hal.json()
        assert hal_data["event"]["date"] == "10-31"
        assert hal_data["proposal"] is not None
        assert hal_data["event"]["proposal_id"] == hal_data["proposal"]["id"]

        # Proposal is visible in /api/evolution immediately
        r_evo = client.get("/api/evolution")
        assert any(p["id"] == hal_data["proposal"]["id"] for p in r_evo.json()["proposals"])

        # Delete the event cleanly
        r_del = client.delete(f"/api/plugins/celebrations/events/{hal_data['event']['id']}")
        assert r_del.status_code == 200
        remaining_ids = [e["id"] for e in r_del.json()["plugin"]["settings"]["events"]]
        assert hal_data["event"]["id"] not in remaining_ids
        assert bday_data["event"]["id"] in remaining_ids


def test_install_from_zip_invalidates_stale_plugin_cache(tmp_path: Path) -> None:
    """Upgrading a plugin via zip must drop any cached context carried over from the prior version."""
    import zipfile
    from datetime import datetime, timezone

    from app.core.plugin_base import PluginContext

    plugins_dir = tmp_path / "plugins"
    shutil.copytree(PROJECT_ROOT / "plugins" / "core_hoodie", plugins_dir / "core_hoodie")
    settings = Settings(
        display_backend="mock",
        gemini_api_key="",
        plugins_dir=str(plugins_dir),
        data_dir=str(tmp_path / "data"),
        hub_registry_dir=str(tmp_path / "hub"),
    )
    pm = PluginManager(settings)
    lp_old = pm.get_plugin("core_hoodie")
    lp_old.cached_context = PluginContext(badge="OLD", summary="Stale cached state")
    lp_old.cached_at = datetime.now(timezone.utc)

    # Re-package core_hoodie into a zip and reinstall it
    buf = BytesIO()
    src_dir = pm.plugins_dir / "core_hoodie"
    with zipfile.ZipFile(buf, "w") as zf:
        for f in src_dir.rglob("*"):
            if f.is_file():
                zf.write(f, f"core_hoodie/{f.relative_to(src_dir)}")

    lp_new = pm.install_from_zip_bytes(buf.getvalue())
    assert lp_new.cached_context is None
    assert lp_new.cached_at is None


def test_all_in_one_local_plugin_zip_and_standalone_vital_mappings_upload(tmp_path: Path) -> None:
    import json
    import zipfile
    from datetime import datetime, timezone

    plugins_dir = tmp_path / "plugins"
    shutil.copytree(PROJECT_ROOT / "plugins" / "core_hoodie", plugins_dir / "core_hoodie")
    settings = Settings(
        display_backend="mock",
        gemini_api_key="",
        plugins_dir=str(plugins_dir),
        data_dir=str(tmp_path / "data"),
        hub_registry_dir=str(tmp_path / "hub"),
        evolution_enabled=False,
    )
    app = create_app(settings, run_scheduler=False)

    with TestClient(app) as client:
        # 1. All-in-one zip with local_only: true + plugin.yaml custom_stats/vital_mappings + vital_mappings.json
        bundle_buf = BytesIO()
        with zipfile.ZipFile(bundle_buf, "w") as zf:
            zf.writestr(
                "tea_timer/plugin.yaml",
                "\n".join(
                    [
                        "id: tea_timer",
                        "name: Tea Timer",
                        'version: "1.0.0"',
                        "local_only: true",
                        "priority: 62",
                        "sprites:",
                        '  steep: "Steeping tea"',
                        "custom_stats:",
                        "  tea_calm:",
                        '    label: "Tea Calm"',
                        '    kind: "vital"',
                        "    default: 50",
                        "    decay_per_day: -2",
                        "vital_mappings:",
                        "  steep:",
                        "    tea_calm: 9",
                        "    morale: 4",
                    ]
                ),
            )
            zf.writestr(
                "tea_timer/provider.py",
                "\n".join(
                    [
                        "from app.core.plugin_base import BasePlugin",
                        "class Plugin(BasePlugin):",
                        "    async def fetch_context(self, now, settings):",
                        "        return None",
                    ]
                ),
            )
            zf.writestr(
                "tea_timer/vital_mappings.json",
                json.dumps(
                    {
                        "custom_stats": {
                            "tea_aroma": {
                                "label": "Tea Aroma",
                                "kind": "vital",
                                "default": 40,
                                "decay_per_day": -1,
                            }
                        },
                        "plugins": {
                            "tea_timer": {
                                "custom_stats": ["tea_calm", "tea_aroma"],
                                "emotions": {"steep": {"tea_calm": 9, "tea_aroma": 7, "morale": 4}},
                            }
                        },
                    }
                ),
            )

        r_up = client.post(
            "/api/hub/upload",
            files={"file": ("tea_timer.zip", bundle_buf.getvalue(), "application/zip")},
        )
        assert r_up.status_code == 200
        body = r_up.json()
        assert body["kind"] == "plugin"
        assert body["installed"] == "tea_timer"
        assert body["plugin"]["source"] == "local_evolved"
        assert (tmp_path / "data" / "local_plugins" / "tea_timer" / "plugin.yaml").is_file()
        assert not (tmp_path / "data" / "plugins" / "tea_timer").exists()

        soul = app.state.service.soul
        assert "tea_calm" in soul.identity.custom_stats
        assert "tea_aroma" in soul.identity.custom_stats
        applied = soul.apply_action_effects(
            plugin_id="tea_timer",
            emotion="steep",
            hour=15,
            now_utc=datetime.now(timezone.utc),
        )
        assert applied["tea_calm"] == 9
        assert applied["tea_aroma"] == 7

        # 2. Standalone vital_mappings.json zip upload merges cleanly into ./data/local_plugins/vital_mappings.json
        vm_buf = BytesIO()
        with zipfile.ZipFile(vm_buf, "w") as zf:
            zf.writestr(
                "vital_mappings.json",
                json.dumps(
                    {
                        "custom_stats": {
                            "network_curiosity": {
                                "label": "Network Curiosity",
                                "kind": "vital",
                                "default": 55,
                                "decay_per_day": -3,
                            }
                        },
                        "plugins": {
                            "lan_radar": {
                                "custom_stats": ["network_curiosity"],
                                "emotions": {"newcomer": {"network_curiosity": 12}},
                            }
                        },
                    }
                ),
            )
        r_vm = client.post(
            "/api/hub/upload",
            files={"file": ("vital_mappings.zip", vm_buf.getvalue(), "application/zip")},
        )
        assert r_vm.status_code == 200
        vm_body = r_vm.json()
        assert vm_body["kind"] == "vital_mappings"
        assert "network_curiosity" in vm_body["registered_stats"]
        assert "lan_radar" in vm_body["plugins"]
        assert (tmp_path / "data" / "local_plugins" / "vital_mappings.json").is_file()
        assert "network_curiosity" in soul.identity.custom_stats

        # 3. Invalid / empty zip without plugin.yaml or vital_mappings.json returns HTTP 400
        bad_buf = BytesIO()
        with zipfile.ZipFile(bad_buf, "w") as zf:
            zf.writestr("readme.txt", "hello")
        r_bad = client.post(
            "/api/hub/upload",
            files={"file": ("invalid.zip", bad_buf.getvalue(), "application/zip")},
        )
        assert r_bad.status_code == 400


def test_rotation_api_persists_spotlight_cadence(tmp_path: Path) -> None:
    plugins_dir = tmp_path / "plugins"
    shutil.copytree(PROJECT_ROOT / "plugins" / "core_hoodie", plugins_dir / "core_hoodie")
    settings = Settings(
        display_backend="mock",
        gemini_api_key="",
        plugins_dir=str(plugins_dir),
        data_dir=str(tmp_path / "data"),
        hub_registry_dir=str(tmp_path / "hub"),
        evolution_enabled=False,
        spotlight_every_n_cycles=4,
    )
    app = create_app(settings, run_scheduler=False)

    with TestClient(app) as client:
        r_get = client.get("/api/rotation")
        assert r_get.status_code == 200
        assert r_get.json()["spotlight_every_n_cycles"] == 4

        r_post = client.post("/api/rotation", json={"spotlight_every_n_cycles": 5})
        assert r_post.status_code == 200
        assert r_post.json()["spotlight_every_n_cycles"] == 5

        r_state = client.get("/api/state")
        assert r_state.status_code == 200
        assert r_state.json()["rotation"]["spotlight_every_n_cycles"] == 5

    # Reload from persisted runtime_state.json preserves setting across restarts
    app2 = create_app(settings, run_scheduler=False)
    with TestClient(app2) as client2:
        assert client2.get("/api/rotation").json()["spotlight_every_n_cycles"] == 5


def test_unified_plugin_hub_ui_and_preview_sprite_endpoint(tmp_path: Path) -> None:
    """Verify card-first Hub HTML contract, preview.png route, and auto hot-reload flags."""
    plugins_dir = tmp_path / "plugins"
    shutil.copytree(PROJECT_ROOT / "plugins" / "core_hoodie", plugins_dir / "core_hoodie")
    hub_dir = tmp_path / "hub"
    hub_dir.mkdir(parents=True, exist_ok=True)
    (hub_dir / "mini_hub.zip").write_bytes(
        _make_hub_zip("mini_hub", "Mini Hub", "mini_s", "happy", "api_url")
    )

    settings = Settings(
        display_backend="mock",
        gemini_api_key="",
        plugins_dir=str(plugins_dir),
        data_dir=str(tmp_path / "data"),
        hub_registry_dir=str(hub_dir),
        evolution_enabled=False,
    )
    app = create_app(settings, run_scheduler=False)

    with TestClient(app) as client:
        # 1. Card-first Hub HTML contract, cache-busted static assets & no manual hot-reload button
        html = client.get("/").text
        assert 'id="plugin-hub-grid"' in html
        assert 'id="plugin-detail-view"' in html
        assert 'id="hub-filter-bar"' in html
        assert 'id="btn-reload-plugins"' not in html
        assert '/static/app.js?v=' in html
        assert '/static/style.css?v=' in html

        # 2. Preview PNG endpoint for installed plugin & 404 for unknown plugin
        r_png = client.get("/api/plugins/core_hoodie/preview.png")
        assert r_png.status_code == 200
        assert r_png.headers["content-type"] == "image/png"
        assert r_png.content.startswith(b"\x89PNG")

        r_missing = client.get("/api/plugins/nonexistent_plug/preview.png")
        assert r_missing.status_code == 404

        # 3. Hub install + .zip upload both report hot_reloaded=True
        r_hub = client.post("/api/hub/install/mini_hub")
        assert r_hub.status_code == 200
        assert r_hub.json()["hot_reloaded"] is True

        up_zip = _make_hub_zip("uploaded_plug", "Uploaded Plug", "up_s", "happy", "token")
        r_up = client.post(
            "/api/hub/upload",
            files={"file": ("uploaded_plug.zip", up_zip, "application/zip")},
        )
        assert r_up.status_code == 200
        assert r_up.json()["hot_reloaded"] is True


def test_hot_reload_plugins_invokes_lifecycle_hooks(tmp_path: Path) -> None:
    """hot_reload_plugins stops old instances and restarts enabled ones when running."""
    import asyncio

    plugins_dir = tmp_path / "plugins"
    shutil.copytree(PROJECT_ROOT / "plugins" / "core_hoodie", plugins_dir / "core_hoodie")
    log_path = tmp_path / "lifecycle.log"

    def _write_life_plugin(version: str) -> bytes:
        buf = BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(
                "life_plug/plugin.yaml",
                f'id: life_plug\nname: Life Plug\nversion: "{version}"\npriority: 50\nsprites: {{}}\nsettings: []\n',
            )
            zf.writestr(
                "life_plug/provider.py",
                "from pathlib import Path\n"
                "from app.core.plugin_base import BasePlugin\n"
                f"LOG = Path({str(log_path)!r})\n"
                "class Plugin(BasePlugin):\n"
                "    async def fetch_context(self, now, settings):\n"
                "        return None\n"
                "    async def on_start(self, settings):\n"
                "        with LOG.open('a', encoding='utf-8') as f:\n"
                f"            f.write('start:{version}\\n')\n"
                "    async def on_stop(self):\n"
                "        with LOG.open('a', encoding='utf-8') as f:\n"
                f"            f.write('stop:{version}\\n')\n",
            )
        return buf.getvalue()

    settings = Settings(
        display_backend="mock",
        gemini_api_key="",
        plugins_dir=str(plugins_dir),
        data_dir=str(tmp_path / "data"),
        hub_registry_dir=str(tmp_path / "hub"),
        evolution_enabled=False,
    )
    pm = PluginManager(settings)
    pm.install_from_zip_bytes(_write_life_plugin("1.0.0"))
    service = ByteSlothService(settings, plugin_manager=pm)

    async def _run() -> None:
        await service.start(run_scheduler=True)
        try:
            prev = pm.list_plugins()
            pm.install_from_zip_bytes(_write_life_plugin("1.1.0"))
            await service.hot_reload_plugins(previous_plugins=prev)
        finally:
            await service.stop()

    asyncio.run(_run())
    lines = log_path.read_text(encoding="utf-8").strip().splitlines()
    assert lines == ["start:1.0.0", "stop:1.0.0", "start:1.1.0", "stop:1.1.0"]


