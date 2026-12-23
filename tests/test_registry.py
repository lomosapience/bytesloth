"""Tests for ByteSloth remote GitHub Plugin Registry client (`app/core/registry.py`) and API."""

from __future__ import annotations

import hashlib
import io
import shutil
import zipfile
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from app.config import Settings
from app.core.plugin_manager import PluginManager
from app.core.registry import PluginRegistryClient, github_raw_to_contents_api, parse_semver
from app.core.service import ByteSlothService
from app.main import create_app

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def test_parse_semver_ordering() -> None:
    assert parse_semver("1.0.0") < parse_semver("1.0.1")
    assert parse_semver("1.9.0") < parse_semver("2.0.0")
    assert parse_semver("v2.0.0") == (2, 0, 0)


def test_github_raw_to_contents_api_conversion() -> None:
    raw = "https://raw.githubusercontent.com/lomosapience/bytesloth-plugins/main/registry.json"
    assert (
        github_raw_to_contents_api(raw)
        == "https://api.github.com/repos/lomosapience/bytesloth-plugins/contents/registry.json?ref=main"
    )
    assert github_raw_to_contents_api("https://example.com/registry.json") is None


def _make_sample_plugin_zip(plugin_id: str, name: str, version: str = "1.2.0") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            f"{plugin_id}/plugin.yaml",
            f"id: {plugin_id}\n"
            f"name: {name}\n"
            f"version: \"{version}\"\n"
            "priority: 75\n"
            "sprites:\n"
            "  healthy: Calm sloth.\n"
            "  alert_down: Alert sloth.\n",
        )
        zf.writestr(
            f"{plugin_id}/provider.py",
            "from app.core.plugin_base import BasePlugin, PluginContext, Scenario\n"
            "class Plugin(BasePlugin):\n"
            "    async def fetch_context(self, now, settings):\n"
            "        return None\n"
            "    def get_preview_scenarios(self):\n"
            "        return []\n",
        )
    return buf.getvalue()


def test_registry_seeding_auth_header_sha256_and_install(tmp_path: Path) -> None:
    plugins_dir = tmp_path / "plugins"
    shutil.copytree(PROJECT_ROOT / "plugins", plugins_dir)
    data_dir = tmp_path / "data"

    zip_bytes = _make_sample_plugin_zip("docker_health_monitor", "Docker Health Monitor", "1.2.0")
    valid_sha = hashlib.sha256(zip_bytes).hexdigest()

    seen_auth_headers: list[str] = []
    registry_url = "https://raw.githubusercontent.com/lomosapience/bytesloth-plugins/main/registry.json"
    zip_url = "https://raw.githubusercontent.com/lomosapience/bytesloth-plugins/main/dist/docker_health_monitor-1.2.0.zip"
    bad_zip_url = "https://raw.githubusercontent.com/lomosapience/bytesloth-plugins/main/dist/tampered-1.0.0.zip"

    def handler(request: httpx.Request) -> httpx.Response:
        seen_auth_headers.append(request.headers.get("authorization", ""))
        if str(request.url) == registry_url:
            return httpx.Response(
                200,
                json={
                    "schema_version": 1,
                    "repository": "lomosapience/bytesloth-plugins",
                    "plugins": [
                        {
                            "id": "docker_health_monitor",
                            "name": "Docker Health Monitor",
                            "version": "1.2.0",
                            "min_core_version": "2.0.0",
                            "description": "Monitors local Docker endpoints.",
                            "priority": 75,
                            "changelog": "Added container health checks.",
                            "download_url": zip_url,
                            "sha256": valid_sha,
                            "size_bytes": len(zip_bytes),
                            "preview_sprite_url": "https://raw.githubusercontent.com/lomosapience/bytesloth-plugins/main/plugins/docker_health_monitor/sprites/healthy/frame_0.png",
                            "sprites": ["healthy", "alert_down"],
                        },
                        {
                            "id": "tampered_pkg",
                            "name": "Tampered Package",
                            "version": "1.0.0",
                            "min_core_version": "2.0.0",
                            "description": "Should fail SHA-256 verification.",
                            "priority": 50,
                            "download_url": bad_zip_url,
                            "sha256": "0" * 64,
                        },
                    ],
                },
            )
        if str(request.url) == zip_url:
            return httpx.Response(200, content=zip_bytes)
        if str(request.url) == bad_zip_url:
            return httpx.Response(200, content=b"not-matching-bytes")
        return httpx.Response(404)

    settings = Settings(
        display_backend="mock",
        gemini_api_key="",
        plugins_dir=str(plugins_dir),
        data_dir=str(data_dir),
        hub_registry_dir=str(PROJECT_ROOT / "hub_registry"),
        plugin_registry_url=registry_url,
        github_registry_token="dummy-private-token-for-test",
    )
    pm = PluginManager(settings)
    pm.update_plugin("weather_outfits", enabled=False)
    pm.update_plugin("system_vitals", new_settings={"check_connectivity": False})
    pm.update_plugin("swedish_fika", new_settings={"enable_winter_blues": False})
    pm.update_plugin("jewish_holidays", new_settings={"use_live_hebcal": False})
    pm.update_plugin("biathlon", new_settings={"use_live_ical": False})

    reg_client = PluginRegistryClient(
        settings, pm, http_transport=httpx.MockTransport(handler)
    )
    service = ByteSlothService(settings, plugin_manager=pm, registry=reg_client)
    app = create_app(settings, service=service, run_scheduler=False)

    # Default registry_sources.json auto-seeded inside <data_dir>/config/
    assert (data_dir / "config" / "registry_sources.json").exists()

    with TestClient(app) as client:
        # 1. Check for Updates fetches remote registry.json with Bearer token header
        r_check = client.post("/api/registry/check")
        assert r_check.status_code == 200
        payload = r_check.json()
        assert payload["repository"] == "lomosapience/bytesloth-plugins"
        assert payload["token_configured"] is True
        assert len(payload["plugins"]) == 2
        assert seen_auth_headers[0] == "Bearer dummy-private-token-for-test"

        # 2. Tampered archive fails SHA-256 verification with 400
        r_bad = client.post("/api/registry/install/tampered_pkg")
        assert r_bad.status_code == 400
        assert "SHA-256 mismatch" in r_bad.json()["detail"]

        # 3. Valid archive installs cleanly into ./data/plugins/ overlay and hot-reloads
        r_ok = client.post("/api/registry/install/docker_health_monitor")
        assert r_ok.status_code == 200
        assert r_ok.json()["installed"] == "docker_health_monitor"
        assert r_ok.json()["hot_reloaded"] is True
        assert (data_dir / "plugins" / "docker_health_monitor" / "plugin.yaml").exists()
        assert not (plugins_dir / "docker_health_monitor").exists()


def test_calendar_events_timed_appointment_and_sprite_proposal(tmp_path: Path) -> None:
    plugins_dir = tmp_path / "plugins"
    shutil.copytree(PROJECT_ROOT / "plugins", plugins_dir)
    cal_dir = plugins_dir / "calendar_events"
    cal_dir.mkdir()
    (cal_dir / "plugin.yaml").write_text(
        "id: calendar_events\n"
        "name: Calendar & Appointments\n"
        "version: '1.0.0'\n"
        "priority: 95\n"
        "sprites:\n"
        "  reminder: Watch check\n"
        "  hurry: Grab keys\n"
        "  focus: Checklist\n"
        "  travel: Ticket\n"
        "settings:\n"
        "  - key: events\n"
        "    label: Scheduled Appointments\n"
        "    type: calendar_events\n"
        "    default: []\n",
        encoding="utf-8",
    )
    (cal_dir / "provider.py").write_text(
        "from app.core.plugin_base import BasePlugin\n"
        "class Plugin(BasePlugin):\n"
        "    async def fetch_context(self, now, settings):\n"
        "        return None\n",
        encoding="utf-8",
    )

    settings = Settings(
        display_backend="mock",
        gemini_api_key="",
        plugins_dir=str(plugins_dir),
        data_dir=str(tmp_path / "data"),
        hub_registry_dir=str(PROJECT_ROOT / "hub_registry"),
    )
    pm = PluginManager(settings)
    pm.update_plugin("weather_outfits", enabled=False)
    pm.update_plugin("system_vitals", new_settings={"check_connectivity": False})
    pm.update_plugin("swedish_fika", new_settings={"enable_winter_blues": False})
    pm.update_plugin("jewish_holidays", new_settings={"use_live_hebcal": False})
    pm.update_plugin("biathlon", new_settings={"use_live_ical": False})

    app = create_app(settings, service=ByteSlothService(settings, plugin_manager=pm), run_scheduler=False)
    with TestClient(app) as client:
        r_add = client.post(
            "/api/plugins/calendar_events/events",
            json={
                "date": "2027-01-17",
                "time": "13:00",
                "description": "Vet appointment for our dog",
            },
        )
        assert r_add.status_code == 200
        body = r_add.json()
        assert body["event"]["date"] == "2027-01-17"
        assert body["event"]["time"] == "13:00"
        assert body["event"]["emotion"] == "reminder"
        assert body["proposal"] is not None
        assert body["event"]["proposal_id"] == body["proposal"]["id"]

        # Rejects invalid time format cleanly
        r_bad = client.post(
            "/api/plugins/calendar_events/events",
            json={"date": "2027-01-17", "time": "99:99", "description": "Bad time"},
        )
        assert r_bad.status_code == 400


def test_registry_update_all_plugins_endpoint(tmp_path: Path) -> None:
    plugins_dir = tmp_path / "plugins"
    shutil.copytree(PROJECT_ROOT / "plugins", plugins_dir)
    data_dir = tmp_path / "data"

    # Pre-install two plugins at v1.0.0 (one will update cleanly, one has tampered sha to test partial failure)
    # and one plugin already up to date at v1.2.0; plus one NOT installed (must NOT be auto-installed).
    for pid, ver in (("alpha_plug", "1.0.0"), ("beta_plug", "1.0.0"), ("uptodate_plug", "1.2.0")):
        pdir = plugins_dir / pid
        pdir.mkdir()
        (pdir / "plugin.yaml").write_text(
            f"id: {pid}\nname: {pid}\nversion: '{ver}'\npriority: 50\nsprites:\n  healthy: Ok\n",
            encoding="utf-8",
        )
        (pdir / "provider.py").write_text(
            "from app.core.plugin_base import BasePlugin\n"
            "class Plugin(BasePlugin):\n"
            "    async def fetch_context(self, now, settings):\n"
            "        return None\n",
            encoding="utf-8",
        )

    alpha_zip = _make_sample_plugin_zip("alpha_plug", "Alpha Plugin", "1.1.0")
    alpha_sha = hashlib.sha256(alpha_zip).hexdigest()
    registry_url = "https://raw.githubusercontent.com/lomosapience/bytesloth-plugins/main/registry.json"
    alpha_url = "https://raw.githubusercontent.com/lomosapience/bytesloth-plugins/main/dist/alpha_plug-1.1.0.zip"
    beta_url = "https://raw.githubusercontent.com/lomosapience/bytesloth-plugins/main/dist/beta_plug-1.1.0.zip"
    uninstalled_url = "https://raw.githubusercontent.com/lomosapience/bytesloth-plugins/main/dist/gamma_plug-1.0.0.zip"

    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == registry_url:
            return httpx.Response(
                200,
                json={
                    "schema_version": 1,
                    "repository": "lomosapience/bytesloth-plugins",
                    "plugins": [
                        {
                            "id": "alpha_plug",
                            "name": "Alpha Plugin",
                            "version": "1.1.0",
                            "min_core_version": "2.0.0",
                            "download_url": alpha_url,
                            "sha256": alpha_sha,
                        },
                        {
                            "id": "beta_plug",
                            "name": "Beta Plugin",
                            "version": "1.1.0",
                            "min_core_version": "2.0.0",
                            "download_url": beta_url,
                            "sha256": "f" * 64,  # intentional sha mismatch
                        },
                        {
                            "id": "uptodate_plug",
                            "name": "Up-To-Date Plugin",
                            "version": "1.2.0",
                            "min_core_version": "2.0.0",
                            "download_url": "https://example.com/noop.zip",
                            "sha256": "",
                        },
                        {
                            "id": "gamma_plug",
                            "name": "Uninstalled Plugin",
                            "version": "1.0.0",
                            "min_core_version": "2.0.0",
                            "download_url": uninstalled_url,
                            "sha256": "",
                        },
                    ],
                },
            )
        if str(request.url) == alpha_url:
            return httpx.Response(200, content=alpha_zip)
        if str(request.url) == beta_url:
            return httpx.Response(200, content=b"tampered")
        return httpx.Response(404)

    settings = Settings(
        display_backend="mock",
        gemini_api_key="",
        plugins_dir=str(plugins_dir),
        data_dir=str(data_dir),
        hub_registry_dir=str(PROJECT_ROOT / "hub_registry"),
        plugin_registry_url=registry_url,
    )
    pm = PluginManager(settings)
    pm.update_plugin("weather_outfits", enabled=False)
    pm.update_plugin("system_vitals", new_settings={"check_connectivity": False})
    pm.update_plugin("swedish_fika", new_settings={"enable_winter_blues": False})
    pm.update_plugin("jewish_holidays", new_settings={"use_live_hebcal": False})
    pm.update_plugin("biathlon", new_settings={"use_live_ical": False})

    reg_client = PluginRegistryClient(settings, pm, http_transport=httpx.MockTransport(handler))
    service = ByteSlothService(settings, plugin_manager=pm, registry=reg_client)
    app = create_app(settings, service=service, run_scheduler=False)

    with TestClient(app) as client:
        r_check = client.post("/api/registry/check")
        assert r_check.status_code == 200
        assert r_check.json()["updates_available"] == 2

        r_all = client.post("/api/registry/update-all")
        assert r_all.status_code == 200
        body = r_all.json()
        assert body["hot_reloaded"] is True
        assert body["updated_count"] == 1
        assert body["updated"][0]["id"] == "alpha_plug"
        assert body["updated"][0]["from_version"] == "1.0.0"
        assert body["updated"][0]["to_version"] == "1.1.0"
        assert body["failed_count"] == 1
        assert body["failed"][0]["id"] == "beta_plug"
        # Uninstalled plugin was NOT installed; already-up-to-date was untouched
        assert not (plugins_dir / "gamma_plug").exists()
        assert not (data_dir / "plugins" / "gamma_plug").exists()
        assert pm.get_plugin("alpha_plug").manifest.version == "1.1.0"
        assert pm.get_plugin("alpha_plug").plugin_dir == data_dir / "plugins" / "alpha_plug"
        # Built-in plugins/alpha_plug stays untouched at v1.0.0 (zero git-pull conflicts!)
        assert "1.0.0" in (plugins_dir / "alpha_plug" / "plugin.yaml").read_text(encoding="utf-8")
        assert pm.get_plugin("uptodate_plug").manifest.version == "1.2.0"
        assert body["registry"]["updates_available"] == 1


def test_local_evolved_plugins_and_sprites_never_conflict_with_remote_updates(tmp_path: Path) -> None:
    from PIL import Image

    plugins_dir = tmp_path / "plugins"
    shutil.copytree(PROJECT_ROOT / "plugins", plugins_dir)
    data_dir = tmp_path / "data"

    # Layer 1 (built-in): v1.0.0 in ./plugins/my_plug/
    builtin_dir = plugins_dir / "my_plug"
    builtin_dir.mkdir()
    (builtin_dir / "plugin.yaml").write_text(
        "id: my_plug\nname: Builtin Plug\nversion: '1.0.0'\npriority: 50\nsprites:\n  calm: Builtin\n",
        encoding="utf-8",
    )
    (builtin_dir / "provider.py").write_text(
        "from app.core.plugin_base import BasePlugin\n"
        "class Plugin(BasePlugin):\n"
        "    async def fetch_context(self, now, settings):\n"
        "        return None\n",
        encoding="utf-8",
    )

    # Layer 3 (local evolved): v1.0.5 in ./data/local_plugins/my_plug/
    local_dir = data_dir / "local_plugins" / "my_plug"
    local_dir.mkdir(parents=True)
    (local_dir / "plugin.yaml").write_text(
        "id: my_plug\nname: Locally Evolved Plug\nversion: '1.0.5'\npriority: 55\nsprites:\n  calm: Local custom\n",
        encoding="utf-8",
    )
    (local_dir / "provider.py").write_text(
        "from app.core.plugin_base import BasePlugin\n"
        "class Plugin(BasePlugin):\n"
        "    async def fetch_context(self, now, settings):\n"
        "        return None\n",
        encoding="utf-8",
    )

    # Local evolved custom sprite in ./data/local_sprites/personal/my_dog/frame_0.png
    local_sp_dir = data_dir / "local_sprites" / "personal" / "my_dog"
    local_sp_dir.mkdir(parents=True)
    Image.new("1", (100, 102), 1).save(local_sp_dir / "frame_0.png")

    remote_zip = _make_sample_plugin_zip("my_plug", "Remote Hub Plug", "2.0.0")
    remote_sha = hashlib.sha256(remote_zip).hexdigest()
    registry_url = "https://raw.githubusercontent.com/lomosapience/bytesloth-plugins/main/registry.json"
    remote_url = "https://raw.githubusercontent.com/lomosapience/bytesloth-plugins/main/dist/my_plug-2.0.0.zip"

    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == registry_url:
            return httpx.Response(
                200,
                json={
                    "schema_version": 1,
                    "repository": "lomosapience/bytesloth-plugins",
                    "plugins": [
                        {
                            "id": "my_plug",
                            "name": "Remote Hub Plug",
                            "version": "2.0.0",
                            "min_core_version": "2.0.0",
                            "download_url": remote_url,
                            "sha256": remote_sha,
                        }
                    ],
                },
            )
        if str(request.url) == remote_url:
            return httpx.Response(200, content=remote_zip)
        return httpx.Response(404)

    settings = Settings(
        display_backend="mock",
        gemini_api_key="",
        plugins_dir=str(plugins_dir),
        data_dir=str(data_dir),
        hub_registry_dir=str(PROJECT_ROOT / "hub_registry"),
        plugin_registry_url=registry_url,
    )
    pm = PluginManager(settings)
    pm.update_plugin("weather_outfits", enabled=False)
    pm.update_plugin("system_vitals", new_settings={"check_connectivity": False})
    pm.update_plugin("swedish_fika", new_settings={"enable_winter_blues": False})
    pm.update_plugin("jewish_holidays", new_settings={"use_live_hebcal": False})
    pm.update_plugin("biathlon", new_settings={"use_live_ical": False})

    # Layer 3 wins over Layer 1, and local evolved sprite is auto-indexed into SpriteRegistry
    loaded = pm.get_plugin("my_plug")
    assert loaded.manifest.version == "1.0.5"
    assert loaded.manifest.name == "Locally Evolved Plug"
    assert pm.has_local_override("my_plug") is True
    sp = pm.sprite_registry.get("personal", "my_dog")
    assert sp is not None and sp.source == "local_evolved"

    reg_client = PluginRegistryClient(settings, pm, http_transport=httpx.MockTransport(handler))
    service = ByteSlothService(settings, plugin_manager=pm, registry=reg_client)
    app = create_app(settings, service=service, run_scheduler=False)

    with TestClient(app) as client:
        r_check = client.post("/api/registry/check")
        assert r_check.status_code == 200
        reg_body = r_check.json()
        assert reg_body["updates_available"] == 0
        assert reg_body["local_overrides_count"] == 1
        assert reg_body["plugins"][0]["local_override"] is True
        assert reg_body["plugins"][0]["status"] == "local_override"

        # Update All skips local evolved plugin — never overwrites ./data/local_plugins/my_plug!
        r_all = client.post("/api/registry/update-all")
        assert r_all.status_code == 200
        body = r_all.json()
        assert body["hot_reloaded"] is False
        assert body["updated_count"] == 0
        assert body["skipped_local"] == ["my_plug"]
        assert pm.get_plugin("my_plug").manifest.version == "1.0.5"
        assert "1.0.0" in (builtin_dir / "plugin.yaml").read_text(encoding="utf-8")
        assert (data_dir / "config" / "registry_cache.json").is_file()

    # Fresh PluginRegistryClient restores cached catalog & timestamp across container restarts
    restarted_client = PluginRegistryClient(settings, pm, http_transport=httpx.MockTransport(handler))
    cached_payload = restarted_client.get_registry_payload()
    assert cached_payload["last_checked_at"] == reg_body["last_checked_at"]
    assert len(cached_payload["plugins"]) == 1
    assert cached_payload["plugins"][0]["id"] == "my_plug"
