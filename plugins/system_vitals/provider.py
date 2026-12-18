"""System Vitals & Autonomous Critical Condition Guard plugin (Priority 100, zero external deps)."""

from __future__ import annotations

import asyncio
import os
import shutil
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from app.core.plugin_base import BasePlugin, PluginContext, Scenario


@dataclass
class VitalsSnapshot:
    cpu_temp_c: float | None = None
    mem_pct: float | None = None
    mem_free_mb: int | None = None
    mem_total_mb: int | None = None
    cpu_pct: float | None = None
    disk_pct: float | None = None
    disk_free_mb: int | None = None
    online: bool = True
    undervoltage: bool = False
    thermal_throttled: bool = False
    battery_pct: int | None = None


def read_cpu_temp_c() -> float | None:
    """Read Linux / Raspberry Pi thermal sensor in Celsius without spawning subprocesses."""
    for path in (
        Path("/sys/class/thermal/thermal_zone0/temp"),
        Path("/sys/class/hwmon/hwmon0/temp1_input"),
    ):
        try:
            if path.exists():
                raw = path.read_text(encoding="ascii").strip()
                val = float(raw)
                return round(val / 1000.0 if val > 200 else val, 1)
        except Exception:
            continue
    return None


def read_memory_stats() -> tuple[float | None, int | None, int | None]:
    """Return `(used_pct, free_mb, total_mb)` from Docker cgroup v2 or `/proc/meminfo`."""
    # 1. Container cgroup v2 bounded memory limit (accurate inside Docker)
    try:
        cur_p = Path("/sys/fs/cgroup/memory.current")
        max_p = Path("/sys/fs/cgroup/memory.max")
        if cur_p.exists() and max_p.exists():
            max_raw = max_p.read_text(encoding="ascii").strip()
            if max_raw.isdigit():
                total_b = int(max_raw)
                used_b = int(cur_p.read_text(encoding="ascii").strip())
                if total_b > 0 and total_b < (1 << 50):
                    used_pct = round(min(100.0, (used_b / total_b) * 100.0), 1)
                    free_mb = max(0, int((total_b - used_b) / (1024 * 1024)))
                    total_mb = max(1, int(total_b / (1024 * 1024)))
                    return used_pct, free_mb, total_mb
    except Exception:
        pass

    # 2. Linux host / Raspberry Pi `/proc/meminfo`
    try:
        meminfo = Path("/proc/meminfo")
        if meminfo.exists():
            kv: dict[str, int] = {}
            for line in meminfo.read_text(encoding="ascii").splitlines():
                parts = line.split()
                if len(parts) >= 2 and parts[1].isdigit():
                    kv[parts[0].rstrip(":")] = int(parts[1])
            total_kb = kv.get("MemTotal", 0)
            avail_kb = kv.get("MemAvailable", kv.get("MemFree", 0))
            if total_kb > 0:
                used_pct = round(max(0.0, min(100.0, ((total_kb - avail_kb) / total_kb) * 100.0)), 1)
                return used_pct, int(avail_kb / 1024), int(total_kb / 1024)
    except Exception:
        pass

    return None, None, None


def read_disk_stats() -> tuple[float | None, int | None]:
    """Return `(used_pct, free_mb)` for the persistent data filesystem."""
    target = Path("/app/data") if Path("/app/data").exists() else Path.cwd()
    try:
        usage = shutil.disk_usage(target)
        if usage.total > 0:
            used_pct = round((usage.used / usage.total) * 100.0, 1)
            free_mb = int(usage.free / (1024 * 1024))
            return used_pct, free_mb
    except Exception:
        pass
    return None, None


def read_pi_throttled_flags() -> tuple[bool, bool]:
    """Check Raspberry Pi firmware throttle bits (`0x1` under-voltage, `0x4` thermal throttle)."""
    p = Path("/sys/devices/platform/soc/soc:firmware/get_throttled")
    try:
        if p.exists():
            raw = p.read_text(encoding="ascii").strip()
            flags = int(raw, 16) if raw.startswith("0x") else int(raw)
            return bool(flags & 0x1), bool(flags & 0x4)
    except Exception:
        pass
    return False, False


def read_battery_pct() -> int | None:
    """Read hardware battery percentage (0-100) from Linux power_supply sysfs if a UPS/battery exists."""
    ps_root = Path("/sys/class/power_supply")
    try:
        if not ps_root.is_dir():
            return None
        for child in sorted(ps_root.iterdir()):
            type_file = child / "type"
            cap_file = child / "capacity"
            if not cap_file.is_file():
                continue
            if type_file.is_file():
                ps_type = type_file.read_text(encoding="ascii", errors="ignore").strip().lower()
                if ps_type != "battery":
                    continue
            raw = cap_file.read_text(encoding="ascii", errors="ignore").strip()
            if raw.isdigit():
                return max(0, min(100, int(raw)))
    except Exception:
        pass
    return None


async def check_tcp_connectivity(host: str, port: int, timeout: float = 2.0) -> bool:
    """Lightweight non-blocking TCP reachability probe (no subprocesses, minimal RAM)."""
    try:
        _, writer = await asyncio.wait_for(
            asyncio.open_connection(host, port),
            timeout=max(0.5, timeout),
        )
        writer.close()
        try:
            await writer.wait_closed()
        except Exception:
            pass
        return True
    except Exception:
        return False


def evaluate_vitals(
    snap: VitalsSnapshot,
    settings: dict[str, Any],
    now: datetime | None = None,
) -> PluginContext:
    """Pure evaluation of hardware vitals into ambient telemetry, warnings, periodic check-in, or critical alert."""
    temp_crit = float(settings.get("temp_crit_c", 78))
    temp_warn = float(settings.get("temp_warn_c", 65))
    mem_crit = float(settings.get("mem_crit_pct", 88))
    mem_warn = float(settings.get("mem_warn_pct", 75))
    cpu_crit = float(settings.get("cpu_crit_pct", 92))
    disk_crit = float(settings.get("disk_crit_pct", 92))
    check_net = bool(settings.get("check_connectivity", True))

    ambient: dict[str, Any] = {
        "cpu_temp_c": snap.cpu_temp_c,
        "mem_pct": snap.mem_pct,
        "ram_pct": snap.mem_pct,
        "mem_free_mb": snap.mem_free_mb,
        "cpu_pct": snap.cpu_pct,
        "disk_pct": snap.disk_pct,
        "online": snap.online,
        "undervoltage": snap.undervoltage,
        "battery_pct": snap.battery_pct,
    }

    issues: list[tuple[str, str, str, str, bool]] = []
    # Tuple: (code, emotion, badge, factual_caption, override_sleep)
    if (snap.cpu_temp_c is not None and snap.cpu_temp_c >= temp_crit) or snap.thermal_throttled:
        t_str = f"{snap.cpu_temp_c:.0f}C" if snap.cpu_temp_c is not None else "HOT"
        issues.append(
            (
                "overheat",
                "overheat",
                f"TEMP {t_str}",
                f"CPU OVERHEAT ({t_str})! Thermal guard active. Let me cool down.",
                True,
            )
        )

    if snap.mem_pct is not None and snap.mem_pct >= mem_crit:
        free_note = f" ({snap.mem_free_mb}MB free)" if snap.mem_free_mb is not None else ""
        issues.append(
            (
                "low_memory",
                "low_memory",
                f"RAM {snap.mem_pct:.0f}%",
                f"LOW MEMORY ({snap.mem_pct:.0f}% used{free_note})! Autonomic mode active.",
                True,
            )
        )

    if check_net and not snap.online:
        issues.append(
            (
                "offline",
                "offline",
                "OFFLINE",
                "OFFLINE! Network unreachable. Running in autonomous local mode.",
                False,
            )
        )

    if snap.cpu_pct is not None and snap.cpu_pct >= cpu_crit:
        issues.append(
            (
                "cpu_overload",
                "cpu_overload",
                f"CPU {snap.cpu_pct:.0f}%",
                f"CPU OVERLOAD ({snap.cpu_pct:.0f}%)! Heavy load on the sloth core.",
                True,
            )
        )

    if snap.disk_pct is not None and snap.disk_pct >= disk_crit:
        free_note = f" ({snap.disk_free_mb}MB left)" if snap.disk_free_mb is not None else ""
        issues.append(
            (
                "disk_full",
                "cpu_overload",
                f"DISK {snap.disk_pct:.0f}%",
                f"DISK ALMOST FULL ({snap.disk_pct:.0f}%{free_note})! Prune logs soon.",
                True,
            )
        )

    if snap.undervoltage:
        issues.append(
            (
                "undervoltage",
                "low_memory",
                "LOW VOLT",
                "POWER BROWNOUT! Pi under-voltage detected. Check USB PSU.",
                True,
            )
        )

    if not issues:
        # Early non-critical warnings (warm CPU or elevated RAM) before critical guard trips
        if snap.cpu_temp_c is not None and snap.cpu_temp_c >= temp_warn:
            t_str = f"{snap.cpu_temp_c:.0f}C"
            return PluginContext(
                badge=f"WARM {t_str}"[:12],
                summary=f"Raspberry Pi CPU is running warm ({t_str}).",
                details=(
                    f"CPU temp is {t_str} (warn threshold {temp_warn:.0f}C, critical {temp_crit:.0f}C). "
                    "MUST choose emotion='overheat'. Give a lighthearted heads-up to keep airflow clear."
                ),
                preferred_emotion="overheat",
                info_line=f"CPU {t_str} | RAM {snap.mem_pct:.0f}%" if snap.mem_pct is not None else f"CPU {t_str}",
                fallback_captions=[f"CPU warming up ({t_str}). Cracking open a virtual window."],
                triggers_costume=True,
                ambient_data=ambient,
                event_signature=f"vitals:warn:overheat:{int(snap.cpu_temp_c)}",
                live_poll_seconds=30,
                autonomous=False,
                override_sleep=False,
                stat_deltas={"stress": 6, "restfulness": -3, "morale": -2},
            )

        if snap.mem_pct is not None and snap.mem_pct >= mem_warn:
            free_note = f" ({snap.mem_free_mb}MB free)" if snap.mem_free_mb is not None else ""
            return PluginContext(
                badge=f"RAM {snap.mem_pct:.0f}%"[:12],
                summary=f"Memory pressure elevated ({snap.mem_pct:.0f}% used{free_note}).",
                details=(
                    f"RAM usage is {snap.mem_pct:.0f}%{free_note} (warn {mem_warn:.0f}%, crit {mem_crit:.0f}%). "
                    "MUST choose emotion='low_memory'. Remind user gently about Pi Zero 2 W's 512MB RAM."
                ),
                preferred_emotion="low_memory",
                info_line=f"RAM {snap.mem_pct:.0f}%{free_note}"[:22],
                fallback_captions=[f"RAM getting cozy ({snap.mem_pct:.0f}% used). Watching every megabyte."],
                triggers_costume=True,
                ambient_data=ambient,
                event_signature=f"vitals:warn:low_memory:{int(snap.mem_pct // 5) * 5}",
                live_poll_seconds=30,
                autonomous=False,
                override_sleep=False,
                stat_deltas={"stress": 6, "focus": -3, "restfulness": -2},
            )

        parts: list[str] = []
        if snap.cpu_temp_c is not None:
            parts.append(f"CPU {snap.cpu_temp_c:.0f}C")
        if snap.mem_pct is not None:
            parts.append(f"RAM {snap.mem_pct:.0f}%")
        if snap.cpu_pct is not None:
            parts.append(f"Load {snap.cpu_pct:.0f}%")
        if snap.disk_pct is not None:
            parts.append(f"Disk {snap.disk_pct:.0f}%")
        parts.append("Online" if snap.online else "Offline")

        # Brief daytime periodic vitals check-in (e.g., 10:00 and 16:00 for 15 minutes)
        if (
            now is not None
            and bool(settings.get("periodic_check_enabled", True))
            and 9 <= now.hour <= 20
            and now.minute < 15
        ):
            step_h = max(2, min(12, int(settings.get("periodic_check_hours", 6))))
            if (now.hour - 10) % step_h == 0:
                # Pick the sprite matching whichever metric is currently closest to its threshold
                ratios = [
                    ("overheat", (snap.cpu_temp_c or 0.0) / max(1.0, temp_crit)),
                    ("low_memory", (snap.mem_pct or 0.0) / max(1.0, mem_crit)),
                    ("cpu_overload", (snap.cpu_pct or 0.0) / max(1.0, cpu_crit)),
                ]
                check_emotion = max(ratios, key=lambda r: r[1])[0]
                summary_line = ", ".join(parts)
                return PluginContext(
                    badge="VITALS OK",
                    summary=f"Scheduled hardware self-check: {summary_line}.",
                    details=(
                        f"Routine Pi Zero 2 W vitals check: {summary_line}. All metrics healthy. "
                        f"MUST choose emotion='{check_emotion}'. Report the healthy diagnostic cheerfully."
                    ),
                    preferred_emotion=check_emotion,
                    info_line=summary_line[:22],
                    fallback_captions=[f"Vitals check OK: {summary_line[:48]}."],
                    triggers_costume=True,
                    ambient_data=ambient,
                    event_signature=f"vitals:checkin:{now.strftime('%Y-%m-%d-%H')}",
                    live_poll_seconds=30,
                    autonomous=False,
                    override_sleep=False,
                    stat_deltas={"stress": -3, "focus": 2, "discipline": 1},
                )

        return PluginContext(
            badge="VITALS OK",
            summary=f"System vitals healthy ({', '.join(parts)}).",
            details="All hardware vitals within safe limits.",
            triggers_costume=False,
            ambient_data=ambient,
            live_poll_seconds=30,
        )

    primary_code, emotion, badge, caption, override_sleep = issues[0]
    all_codes = "+".join(i[0] for i in issues)
    details = f"{'; '.join(i[3] for i in issues)} MUST choose emotion='{emotion}'."
    info_parts = []
    if snap.cpu_temp_c is not None:
        info_parts.append(f"CPU {snap.cpu_temp_c:.0f}C")
    if snap.mem_pct is not None:
        info_parts.append(f"RAM {snap.mem_pct:.0f}%")

    return PluginContext(
        badge=badge[:12],
        summary=f"CRITICAL SYSTEM CONDITION: {all_codes}!",
        details=details,
        preferred_emotion=emotion,
        info_line=" | ".join(info_parts)[:22],
        fallback_captions=[caption],
        triggers_costume=True,
        ambient_data=ambient,
        event_signature=f"vitals:crit:{all_codes}",
        live_poll_seconds=15,
        autonomous=True,
        override_sleep=override_sleep,
        stat_deltas={"stress": 12, "morale": -6, "restfulness": -6, "focus": -4},
    )


class Plugin(BasePlugin):
    def __init__(self, manifest, plugin_dir) -> None:
        super().__init__(manifest, plugin_dir)
        self._prev_cpu_totals: tuple[int, int] | None = None

    def _read_cpu_pct(self) -> float | None:
        """Compute non-blocking CPU utilization % from `/proc/stat` deltas (or loadavg fallback)."""
        proc_stat = Path("/proc/stat")
        try:
            if proc_stat.exists():
                first_line = proc_stat.read_text(encoding="ascii").splitlines()[0]
                nums = [int(x) for x in first_line.split()[1:9]]
                idle = nums[3] + (nums[4] if len(nums) > 4 else 0)
                total = sum(nums)
                if self._prev_cpu_totals is not None:
                    prev_idle, prev_total = self._prev_cpu_totals
                    d_total = total - prev_total
                    d_idle = idle - prev_idle
                    self._prev_cpu_totals = (idle, total)
                    if d_total > 0:
                        return round(max(0.0, min(100.0, (1.0 - d_idle / d_total) * 100.0)), 1)
                else:
                    self._prev_cpu_totals = (idle, total)
        except Exception:
            pass

        try:
            load1 = os.getloadavg()[0]
            cpus = os.cpu_count() or 1
            return round(min(100.0, (load1 / cpus) * 100.0), 1)
        except Exception:
            return None

    async def fetch_context(
        self, now: datetime, settings: dict[str, Any]
    ) -> PluginContext | None:
        cpu_temp = read_cpu_temp_c()
        mem_pct, mem_free_mb, mem_total_mb = read_memory_stats()
        cpu_pct = self._read_cpu_pct()
        disk_pct, disk_free_mb = read_disk_stats()
        undervoltage, thermal_throttled = read_pi_throttled_flags()
        battery_pct = read_battery_pct()

        online = True
        if settings.get("check_connectivity", True):
            host = str(settings.get("connectivity_host") or "1.1.1.1").strip()
            port = int(settings.get("connectivity_port", 53))
            timeout = float(settings.get("connectivity_timeout_sec", 2.0))
            online = await check_tcp_connectivity(host, port, timeout)

        snap = VitalsSnapshot(
            cpu_temp_c=cpu_temp,
            mem_pct=mem_pct,
            mem_free_mb=mem_free_mb,
            mem_total_mb=mem_total_mb,
            cpu_pct=cpu_pct,
            disk_pct=disk_pct,
            disk_free_mb=disk_free_mb,
            online=online,
            undervoltage=undervoltage,
            thermal_throttled=thermal_throttled,
            battery_pct=battery_pct,
        )
        return evaluate_vitals(snap, settings, now=now)

    def get_preview_scenarios(self) -> list[Scenario]:
        return [
            Scenario(
                id="vitals_overheat",
                label="Simulate Overheat (82C)",
                plugin_id=self.manifest.id,
                context=PluginContext(
                    badge="TEMP 82C",
                    summary="CRITICAL SYSTEM CONDITION: overheat (CPU 82C)!",
                    details="Raspberry Pi CPU thermal sensor hit 82C; throttling active.",
                    preferred_emotion="overheat",
                    fallback_captions=[
                        "CPU OVERHEAT (82C)! Thermal guard active. Let me cool down.",
                    ],
                    ambient_data={"cpu_temp_c": 82.0, "mem_pct": 44.0, "cpu_pct": 68.0, "online": True},
                    event_signature="sim:vitals:overheat",
                    autonomous=True,
                    override_sleep=True,
                ),
            ),
            Scenario(
                id="vitals_low_memory",
                label="Simulate Low RAM (93%)",
                plugin_id=self.manifest.id,
                context=PluginContext(
                    badge="RAM 93%",
                    summary="CRITICAL SYSTEM CONDITION: low_memory (93% RAM used)!",
                    details="Only 34 MB free on Raspberry Pi Zero 2 W. Running autonomous mode.",
                    preferred_emotion="low_memory",
                    fallback_captions=[
                        "LOW MEMORY (93% used, 34MB free)! Autonomic mode active.",
                    ],
                    ambient_data={"cpu_temp_c": 54.0, "mem_pct": 93.0, "mem_free_mb": 34, "online": True},
                    event_signature="sim:vitals:low_memory",
                    autonomous=True,
                    override_sleep=True,
                ),
            ),
            Scenario(
                id="vitals_cpu_overload",
                label="Simulate CPU Overload",
                plugin_id=self.manifest.id,
                context=PluginContext(
                    badge="CPU 97%",
                    summary="CRITICAL SYSTEM CONDITION: cpu_overload (97% CPU)!",
                    details="CPU pegged at 97% across all cores.",
                    preferred_emotion="cpu_overload",
                    fallback_captions=[
                        "CPU OVERLOAD (97%)! Heavy load on the sloth core.",
                    ],
                    ambient_data={"cpu_temp_c": 71.0, "mem_pct": 62.0, "cpu_pct": 97.0, "online": True},
                    event_signature="sim:vitals:cpu_overload",
                    autonomous=True,
                    override_sleep=True,
                ),
            ),
            Scenario(
                id="vitals_offline",
                label="Simulate Offline Mode",
                plugin_id=self.manifest.id,
                context=PluginContext(
                    badge="OFFLINE",
                    summary="CRITICAL SYSTEM CONDITION: offline (no internet)!",
                    details="Network connectivity lost. Operating autonomously without cloud AI.",
                    preferred_emotion="offline",
                    fallback_captions=[
                        "OFFLINE! Network unreachable. Running in autonomous local mode.",
                    ],
                    ambient_data={"cpu_temp_c": 48.0, "mem_pct": 38.0, "cpu_pct": 12.0, "online": False},
                    event_signature="sim:vitals:offline",
                    autonomous=True,
                ),
            ),
        ]
