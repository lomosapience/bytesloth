"""Tests for Home LAN Radar (`/api/radar/*`) core integration."""

from __future__ import annotations

import shutil
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


def _make_settings(tmp_path: Path, *, with_radar_plugin: bool = False) -> Settings:
    repo_root = Path(__file__).resolve().parent.parent
    plugins_dst = tmp_path / "plugins"
    plugins_dst.mkdir(parents=True, exist_ok=True)
    for pid in ("core_hoodie", "system_vitals"):
        shutil.copytree(repo_root / "plugins" / pid, plugins_dst / pid)

    if with_radar_plugin:
        radar_dir = plugins_dst / "lan_radar"
        (radar_dir / "sprites" / "radar_scan").mkdir(parents=True, exist_ok=True)
        (radar_dir / "plugin.yaml").write_text(
            "\n".join(
                [
                    "id: lan_radar",
                    "name: Home LAN Radar",
                    'version: "1.0.0"',
                    "enabled: true",
                    "priority: 94",
                    "ttl_seconds: 45",
                    "sprites:",
                    '  radar_scan: "Detective sloth."',
                    "settings: []",
                ]
            ),
            encoding="utf-8",
        )
        (radar_dir / "README.md").write_text(
            "# Home LAN Radar\n\nRun `sudo bash plugins/lan_radar/scripts/install_host_probe.sh` on your Pi.\n",
            encoding="utf-8",
        )
        (radar_dir / "provider.py").write_text(
            '''
from __future__ import annotations
from datetime import datetime
from typing import Any
from app.core.plugin_base import BasePlugin, PluginContext

class Plugin(BasePlugin):
    def __init__(self, manifest, plugin_dir):
        super().__init__(manifest, plugin_dir)
        self.friends = {}
        self.known = set()
        self.dismissed = False

    async def fetch_context(self, now: datetime, settings: dict[str, Any]) -> PluginContext | None:
        return None

    def get_dashboard_state(self, now: datetime, settings: dict[str, Any]) -> dict[str, Any]:
        return {
            "installed": True,
            "scanner_status": "active",
            "snapshot_path": "/app/radar/snapshot.json",
            "scanned_at": now.isoformat(),
            "snapshot_age_seconds": 5,
            "subnet": "192.168.0.0/24",
            "host_ip": "192.168.0.28",
            "baseline_seeded": True,
            "active_event": None if self.dismissed else {"type": "newcomer", "label": "Apple .45"},
            "devices": [
                {
                    "mac": "aa:bb:cc:11:22:33",
                    "ip": "192.168.0.31",
                    "hostname": "Sergeis-iPhone",
                    "vendor": "Apple",
                    "display_label": "Sergeis-iPhone",
                    "is_self": False,
                    "online": True,
                    "is_friend": "aa:bb:cc:11:22:33" in self.friends,
                    "friend_name": self.friends.get("aa:bb:cc:11:22:33", ""),
                    "is_known": "aa:bb:cc:11:22:33" in self.known,
                    "is_newcomer": "aa:bb:cc:11:22:33" not in self.known and "aa:bb:cc:11:22:33" not in self.friends,
                    "seconds_ago": 5,
                }
            ],
            "friends": [
                {"name": name, "status": "home", "devices": [{"mac": mac, "online": True}]}
                for mac, name in self.friends.items()
            ],
            "counts": {
                "online": 1,
                "total": 1,
                "newcomers": 0 if ("aa:bb:cc:11:22:33" in self.known or "aa:bb:cc:11:22:33" in self.friends) else 1,
                "friends_home": len(self.friends),
                "friends_total": len(self.friends),
            },
        }

    def follow_as_friend(self, mac: str, friend_name: str, device_label: str = "", now=None, settings=None):
        self.friends[mac.lower()] = friend_name
        self.known.add(mac.lower())
        return self.get_dashboard_state(now, settings or {})

    def unfollow_friend(self, mac: str, now=None, settings=None):
        self.friends.pop(mac.lower(), None)
        self.known.add(mac.lower())
        return self.get_dashboard_state(now, settings or {})

    def mark_known(self, mac: str, now=None, settings=None):
        self.known.add(mac.lower())
        return self.get_dashboard_state(now, settings or {})

    def dismiss_active_event(self, now=None, settings=None):
        self.dismissed = True
        return self.get_dashboard_state(now, settings or {})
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


def test_radar_endpoints_when_not_installed(tmp_path: Path) -> None:
    app = create_app(_make_settings(tmp_path, with_radar_plugin=False), run_scheduler=False)
    with TestClient(app) as client:
        resp = client.get("/api/radar/state")
        assert resp.status_code == 200
        assert resp.json() == {"installed": False, "enabled": False}

        resp_add = client.post(
            "/api/radar/friend",
            json={"mac": "aa:bb:cc:11:22:33", "friend_name": "Sergei"},
        )
        assert resp_add.status_code == 404


def test_radar_endpoints_follow_unfollow_known_and_dismiss(tmp_path: Path) -> None:
    app = create_app(_make_settings(tmp_path, with_radar_plugin=True), run_scheduler=False)
    with TestClient(app) as client:
        st = client.get("/api/radar/state").json()
        assert st["installed"] is True
        assert st["enabled"] is True
        assert st["counts"]["newcomers"] == 1

        plugins_payload = client.get("/api/plugins").json()["plugins"]
        radar_meta = next(p for p in plugins_payload if p["id"] == "lan_radar")
        assert "install_host_probe.sh" in radar_meta["readme_md"]

        # Follow as Friend
        followed = client.post(
            "/api/radar/friend",
            json={
                "mac": "aa:bb:cc:11:22:33",
                "friend_name": "Sergei",
                "device_label": "Sergeis-iPhone",
            },
        )
        assert followed.status_code == 200
        body = followed.json()
        assert body["counts"]["friends_total"] == 1
        assert body["counts"]["newcomers"] == 0
        assert body["friends"][0]["name"] == "Sergei"

        # Unfollow moves back to Known
        unfollowed = client.delete("/api/radar/friend/aa:bb:cc:11:22:33")
        assert unfollowed.status_code == 200
        assert unfollowed.json()["counts"]["friends_total"] == 0
        assert unfollowed.json()["counts"]["newcomers"] == 0

        # Mark Known + Dismiss Banner
        known_resp = client.post("/api/radar/known", json={"mac": "aa:bb:cc:11:22:33"})
        assert known_resp.status_code == 200
        dismiss_resp = client.post("/api/radar/dismiss")
        assert dismiss_resp.status_code == 200
        assert dismiss_resp.json()["active_event"] is None
