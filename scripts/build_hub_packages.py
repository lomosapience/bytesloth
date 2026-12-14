#!/usr/bin/env python3
"""Build ready-to-install sample plugin packages (.zip) in ./hub_registry/."""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

PROJECT_ROOT = Path(__file__).resolve().parent.parent
HUB_DIR = PROJECT_ROOT / "hub_registry"


def _make_1bit_badge_sprite(title: str, icon: str, subtitle: str, frame: int = 0) -> bytes:
    """Draw a crisp 88x96 1-bit animated icon sprite frame (0, 1, 2) for packaged hub plugins."""
    w, h = 88, 96
    img = Image.new("1", (w, h), 1)
    d = ImageDraw.Draw(img)
    d.fontmode = "1"
    font = ImageFont.load_default()

    dy = -2 if frame == 1 else (-1 if frame == 2 else 0)
    dx = 1 if (icon == "alert" and frame == 1) else (-1 if (icon == "alert" and frame == 2) else 0)

    # Outer retro hardware card
    d.rounded_rectangle([3, 4, w - 4, h - 4], radius=8, fill=1, outline=0, width=2)

    # Cute cyber-sloth head + visor with idle bob / alert shiver
    d.ellipse([20 + dx, 12 + dy, 68 + dx, 52 + dy], fill=1, outline=0, width=2)
    d.ellipse([26 + dx, 23 + dy, 41 + dx, 35 + dy], fill=0)
    d.ellipse([47 + dx, 23 + dy, 62 + dx, 35 + dy], fill=0)
    d.rounded_rectangle([24 + dx, 21 + dy, 43 + dx, 36 + dy], radius=3, fill=0)
    d.rounded_rectangle([27 + dx, 24 + dy, 40 + dx, 33 + dy], radius=2, fill=1)
    if icon == "alert":
        if frame != 2:  # Blinking exclamation mark
            d.line([(33 + dx, 25 + dy), (33 + dx, 29 + dy)], fill=0, width=2)
            d.point((33 + dx, 31 + dy), fill=0)
        d.ellipse([52 + dx, 27 + dy, 57 + dx, 32 + dy], fill=1)
        d.arc([38 + dx, 39 + dy, 50 + dx, 47 + dy], start=195, end=345, fill=0, width=2)
        if frame > 0:
            d.line([(10, 14 + frame), (15, 19 + frame)], fill=0, width=1)
            d.line([(78, 14 + frame), (73, 19 + frame)], fill=0, width=1)
    else:
        d.line([(30 + dx, 29 + dy), (33 + dx, 31 + dy), (38 + dx, 26 + dy)], fill=0, width=2)
        d.arc([50 + dx, 27 + dy, 59 + dx, 33 + dy], start=190, end=350, fill=1, width=2)
        d.arc([36 + dx, 37 + dy, 52 + dx, 46 + dy], start=15, end=165, fill=0, width=2)
        if frame > 0:
            sx = 12 if frame == 1 else 74
            d.line([(sx - 2, 14), (sx + 2, 14)], fill=0, width=1)
            d.line([(sx, 12), (sx, 16)], fill=0, width=1)
    d.ellipse([41 + dx, 33 + dy, 47 + dx, 38 + dy], fill=0)

    # Bottom status ribbon with blinking status LED dot
    d.rectangle([6, 58, w - 7, 88], fill=0)
    d.text((10, 62), title[:11].upper(), fill=1, font=font)
    d.text((10, 75), subtitle[:11].upper(), fill=1, font=font)
    if frame % 2 == 0:
        d.rectangle([w - 13, 62, w - 10, 65], fill=1)

    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


DOCKER_PLUGIN_YAML = """id: docker_health_monitor
name: Docker & HTTP Health Monitor
version: "1.0.0"
description: Watches configured local/homelab HTTP health endpoints and alerts if any service goes down.
enabled: true
priority: 90
ttl_seconds: 120
persona_hint: >
  DevOps cyber-sloth watching container health checks. Calm and smug when all
  services return 200 OK; dramatically panicked if a container stops responding.
sprites:
  healthy: "Cyber-sloth giving a calm checkmark when all monitored containers are healthy."
  alert_down: "Cyber-sloth with exclamation mark visor reacting to an unreachable container."
settings:
  - key: endpoints
    label: Health URLs to Monitor (one per line or comma-separated)
    type: list
    default:
      - "http://127.0.0.1:8080/health"
    description: HTTP GET endpoints expected to return status < 400.
  - key: timeout_seconds
    label: Request Timeout (seconds)
    type: number
    default: 3
    description: Per-endpoint HTTP timeout before marking a service down.
"""

DOCKER_PROVIDER_PY = '''"""Docker & HTTP service health monitor plugin."""

from __future__ import annotations

from datetime import datetime
from typing import Any

import httpx

from app.core.plugin_base import BasePlugin, PluginContext, Scenario


class Plugin(BasePlugin):
    async def fetch_context(
        self, now: datetime, settings: dict[str, Any]
    ) -> PluginContext | None:
        urls = [str(u).strip() for u in (settings.get("endpoints") or []) if str(u).strip()]
        if not urls:
            return None

        timeout_s = max(1.0, float(settings.get("timeout_seconds", 3)))
        down: list[str] = []

        async with httpx.AsyncClient(timeout=timeout_s) as client:
            for url in urls:
                try:
                    resp = await client.get(url)
                    if resp.status_code >= 400:
                        down.append(f"{url} (HTTP {resp.status_code})")
                except Exception:
                    down.append(url)

        if down:
            return PluginContext(
                badge="SVC DOWN",
                summary=f"{len(down)} monitored service(s) unreachable!",
                details=f"Failing endpoints: {', '.join(down[:3])}",
                preferred_emotion="alert_down",
                fallback_captions=[
                    "Container health check failed! Grab coffee and check logs.",
                    "Alert: a monitored endpoint just went dark!",
                ],
                triggers_costume=True,
                ambient_data={"services_down": len(down)},
            )

        return PluginContext(
            badge="OPS OK",
            summary=f"All {len(urls)} monitored service(s) healthy.",
            triggers_costume=False,
            ambient_data={"services_down": 0, "services_checked": len(urls)},
        )

    def get_preview_scenarios(self) -> list[Scenario]:
        return [
            Scenario(
                id="docker_service_down",
                label="Simulate Service Down",
                plugin_id=self.manifest.id,
                context=PluginContext(
                    badge="SVC DOWN",
                    summary="Production API health check timed out!",
                    details="Endpoint https://api.homelab.local/health returned HTTP 503.",
                    preferred_emotion="alert_down",
                    fallback_captions=[
                        "HTTP 503 on homelab API! Time to tail docker logs.",
                    ],
                ),
            ),
            Scenario(
                id="docker_all_healthy",
                label="Simulate Ops Green",
                plugin_id=self.manifest.id,
                context=PluginContext(
                    badge="OPS OK",
                    summary="All Docker containers healthy with low CPU.",
                    details="Zero restarts, green metrics across the entire stack.",
                    preferred_emotion="healthy",
                    fallback_captions=[
                        "All containers green. Returning to scheduled sloth nap.",
                    ],
                ),
            ),
        ]
'''

SL_PLUGIN_YAML = """id: stockholm_transit_alert
name: Stockholm SL Transit Alert
version: "1.0.0"
description: Checks Stockholm SL public transit disruptions for your favorite line or station.
enabled: true
priority: 82
ttl_seconds: 300
persona_hint: >
  Stockholm commuter cyber-sloth watching SL Tunnelbana and Pendeltag lines.
  Mildly sarcastic about winter delays, switch failures, and snowy platforms.
sprites:
  transit_smooth: "Cyber-sloth smiling calmly because Stockholm SL trains are running on time."
  transit_delay: "Cyber-sloth alerting you to an SL Tunnelbana or Pendeltag disruption."
settings:
  - key: line_filter
    label: Line / Station Keyword
    type: string
    default: "19"
    description: Line number or station name to watch (e.g. 19, 14, T-Centralen).
  - key: alert_only_on_delay
    label: Only Activate Costume on Disruptions
    type: boolean
    default: true
    description: Keep everyday hoodie unless a matching SL disruption is active.
"""

SL_PROVIDER_PY = '''"""Stockholm SL public transit disruption monitor plugin."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

import httpx

from app.core.plugin_base import BasePlugin, PluginContext, Scenario

logger = logging.getLogger(__name__)


class Plugin(BasePlugin):
    async def fetch_context(
        self, now: datetime, settings: dict[str, Any]
    ) -> PluginContext | None:
        keyword = str(settings.get("line_filter", "19")).strip().lower()
        alert_only = bool(settings.get("alert_only_on_delay", True))

        # Keyless SL Transport deviations endpoint
        url = "https://deviations.integration.sl.se/v1/messages"
        try:
            async with httpx.AsyncClient(timeout=6.0) as client:
                resp = await client.get(url, params={"future": "false"})
                resp.raise_for_status()
                messages = resp.json()
        except Exception as exc:
            logger.debug("SL deviations fetch skipped/failed: %s", exc)
            return None

        matches: list[str] = []
        if isinstance(messages, list):
            for msg in messages:
                scope_str = str(msg.get("scope", "")).lower()
                variants = msg.get("message_variants") or []
                header = str(variants[0].get("header", "")) if variants else ""
                if not keyword or keyword in scope_str or keyword in header.lower():
                    if header:
                        matches.append(header)

        if matches:
            return PluginContext(
                badge="SL DELAY",
                summary=f"SL transit alert on {keyword or 'Stockholm network'}: {matches[0][:50]}",
                details="; ".join(matches[:2]),
                preferred_emotion="transit_delay",
                fallback_captions=[
                    f"SL delay on line {keyword}! Work from home looks smart.",
                    "Tunnelbana hiccup detected. Pour another coffee first.",
                ],
                triggers_costume=True,
                ambient_data={"sl_alerts": len(matches)},
            )

        return PluginContext(
            badge="SL OK",
            summary=f"Stockholm SL line {keyword or 'network'} running smoothly.",
            preferred_emotion="transit_smooth",
            fallback_captions=[
                f"SL line {keyword} is actually on time! Grab your jacket.",
            ],
            triggers_costume=not alert_only,
            ambient_data={"sl_alerts": 0},
        )

    def get_preview_scenarios(self) -> list[Scenario]:
        return [
            Scenario(
                id="sl_transit_delay",
                label="Simulate SL Delay",
                plugin_id=self.manifest.id,
                context=PluginContext(
                    badge="SL DELAY",
                    summary="SL Tunnelbana Green Line signal delay near Slussen!",
                    details="15-minute delays due to winter switch failure.",
                    preferred_emotion="transit_delay",
                    fallback_captions=[
                        "SL delay at Slussen! Officially switching to remote mode.",
                    ],
                ),
            ),
        ]
'''


def build_zip(
    zip_path: Path,
    plugin_id: str,
    yaml_text: str,
    provider_text: str,
    sprites: dict[str, list[bytes]],
) -> None:
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(f"{plugin_id}/plugin.yaml", yaml_text)
        zf.writestr(f"{plugin_id}/provider.py", provider_text)
        for emotion, frames in sprites.items():
            for idx, png_bytes in enumerate(frames):
                zf.writestr(f"{plugin_id}/sprites/{emotion}/frame_{idx}.png", png_bytes)
    print(f"  [HUB] Packaged {zip_path.relative_to(PROJECT_ROOT)} ({zip_path.stat().st_size} bytes)")


def main() -> None:
    HUB_DIR.mkdir(parents=True, exist_ok=True)

    build_zip(
        HUB_DIR / "docker_health_monitor.zip",
        "docker_health_monitor",
        DOCKER_PLUGIN_YAML,
        DOCKER_PROVIDER_PY,
        {
            "healthy": [_make_1bit_badge_sprite("DOCKER", "ok", "ALL GREEN", f) for f in range(3)],
            "alert_down": [_make_1bit_badge_sprite("DOCKER", "alert", "SVC DOWN!", f) for f in range(3)],
        },
    )

    build_zip(
        HUB_DIR / "stockholm_transit_alert.zip",
        "stockholm_transit_alert",
        SL_PLUGIN_YAML,
        SL_PROVIDER_PY,
        {
            "transit_smooth": [_make_1bit_badge_sprite("SL METRO", "ok", "ON TIME", f) for f in range(3)],
            "transit_delay": [_make_1bit_badge_sprite("SL ALERT", "alert", "DELAYED!", f) for f in range(3)],
        },
    )

    catalog = {
        "plugins": [
            {
                "id": "docker_health_monitor",
                "name": "Docker & HTTP Health Monitor",
                "version": "1.0.0",
                "priority": 90,
                "package": "docker_health_monitor.zip",
                "description": "Monitors local/homelab HTTP health endpoints and alerts ByteSloth when a service goes down.",
            },
            {
                "id": "stockholm_transit_alert",
                "name": "Stockholm SL Transit Alert",
                "version": "1.0.0",
                "priority": 82,
                "package": "stockholm_transit_alert.zip",
                "description": "Watches keyless Stockholm SL disruption feeds for your Tunnelbana or Pendeltag line.",
            },
        ]
    }
    catalog_path = HUB_DIR / "catalog.json"
    catalog_path.write_text(json.dumps(catalog, indent=2) + "\n", encoding="utf-8")
    print(f"  [HUB] Wrote {catalog_path.relative_to(PROJECT_ROOT)}")


if __name__ == "__main__":
    main()
