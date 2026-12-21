"""Crash-safe atomic file persistence helpers & runtime state store for Raspberry Pi SD cards."""

from __future__ import annotations

import json
import logging
import os
import tempfile
from datetime import date
from pathlib import Path
from typing import Any

from pydantic import BaseModel

logger = logging.getLogger(__name__)


def format_sloth_age(birth_date_iso: str, today: date) -> dict[str, Any]:
    """Compute ByteSloth's exact factual age from its persistent birth date."""
    try:
        born = date.fromisoformat(birth_date_iso[:10])
    except ValueError:
        return {"birth_date": birth_date_iso, "days_old": 0, "years_old": 0, "label": "born today (0 days old)"}

    days = max(0, (today - born).days)
    years = today.year - born.year - ((today.month, today.day) < (born.month, born.day))
    years = max(0, years)

    if days == 0:
        label = f"0 days old (brand new, born today on {born.isoformat()}!)"
    elif days == 1:
        label = f"1 day old (born yesterday, {born.isoformat()})"
    elif years == 0:
        label = f"{days} days old (born {born.isoformat()})"
    elif years == 1:
        label = f"1 year old ({days} days since {born.isoformat()})"
    else:
        label = f"{years} years old ({days} days since {born.isoformat()})"

    return {
        "birth_date": born.isoformat(),
        "days_old": days,
        "years_old": years,
        "born_today": days == 0,
        "label": label,
    }


def atomic_write_text(path: Path, content: str, encoding: str = "utf-8") -> None:
    """Write file atomically (temp file + fsync + os.replace) to survive sudden power loss."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding=encoding) as fh:
            fh.write(content)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, path)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def atomic_write_json(path: Path, data: Any) -> None:
    atomic_write_text(path, json.dumps(data, indent=2, ensure_ascii=True) + "\n")


def append_jsonl_line(path: Path, line: str) -> None:
    """Append a single JSONL line and fsync (minimizes microSD write amplification)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(line.rstrip("\n") + "\n")
        fh.flush()
        os.fsync(fh.fileno())


class RuntimeState(BaseModel):
    """Persisted runtime settings and event dedup state across Pi reboots (`./data/runtime_state.json`)."""

    sloth_birth_date: str | None = None
    animation_enabled: bool | None = None
    animation_interval_seconds: float | None = None
    cadence_mode: str | None = None
    spotlight_every_n_cycles: int | None = None
    last_event_signature: str = ""
    last_evolution_date: str = ""
    last_evolution_at_iso: str = ""


class RuntimeStateStore:
    """Loads and atomically persists `RuntimeState` to `./data/runtime_state.json`."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.state = self._load()

    def _load(self) -> RuntimeState:
        if not self.path.exists():
            return RuntimeState()
        try:
            return RuntimeState.model_validate_json(self.path.read_text(encoding="utf-8"))
        except Exception as exc:
            logger.warning("Failed to parse %s, using defaults: %s", self.path, exc)
            return RuntimeState()

    def save(self) -> None:
        atomic_write_text(self.path, self.state.model_dump_json(indent=2) + "\n")
