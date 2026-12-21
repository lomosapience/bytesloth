"""Lightweight persistent quota, cooldown, and round-robin state for LLMRouter."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from app.core.llm_router.config import ResetPolicy
from app.core.persistence import atomic_write_json

logger = logging.getLogger(__name__)


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _parse_iso_utc(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        return _ensure_utc(dt)
    except ValueError:
        return None


def compute_reset_window(now_utc: datetime, policy: ResetPolicy) -> tuple[str, datetime]:
    """Return `(current_window_id, next_reset_utc_with_buffer)` in `policy.timezone`.

    Handles DST transitions safely via stdlib `zoneinfo.ZoneInfo`.
    """
    utc_now = _ensure_utc(now_utc)
    tz = ZoneInfo(policy.timezone)
    local_now = utc_now.astimezone(tz)
    reset_h, reset_m = policy.reset_hour_minute

    today_reset_local = local_now.replace(
        hour=reset_h, minute=reset_m, second=0, microsecond=0
    )
    if local_now >= today_reset_local:
        window_start_local = today_reset_local
        next_day = local_now.date() + timedelta(days=1)
        next_reset_local = datetime(
            next_day.year, next_day.month, next_day.day, reset_h, reset_m, tzinfo=tz
        )
    else:
        prev_day = local_now.date() - timedelta(days=1)
        window_start_local = datetime(
            prev_day.year, prev_day.month, prev_day.day, reset_h, reset_m, tzinfo=tz
        )
        next_reset_local = today_reset_local

    window_id = f"{window_start_local.strftime('%Y-%m-%dT%H:%M')}@{policy.timezone}"
    next_reset_utc = next_reset_local.astimezone(timezone.utc) + timedelta(
        minutes=int(policy.buffer_minutes)
    )
    return window_id, next_reset_utc


class ModelRuntimeState(BaseModel):
    """Persisted per-model circuit-breaker and local RPD counter."""

    cooldown_until_iso: str | None = None
    exhausted_until_iso: str | None = None
    rpd_window_id: str = ""
    requests_today: int = 0
    last_error: str | None = None
    last_used_iso: str | None = None


class RouterPersistedState(BaseModel):
    """Top-level JSON state file surviving Raspberry Pi reboots."""

    version: int = 1
    updated_at: str = ""
    pool_cursors: dict[str, int] = Field(default_factory=dict)
    models: dict[str, ModelRuntimeState] = Field(default_factory=dict)


class RouterStateStore:
    """In-memory + lightweight atomic JSON state store for round-robin, cooldowns, and RPD limits."""

    def __init__(self, state_path: Path | None = None) -> None:
        self.state_path = state_path
        self._state: RouterPersistedState = self._load()
        # Ephemeral 60s sliding window: model_id -> list[(unix_ts, est_tokens)]
        self._minute_hits: dict[str, list[tuple[float, int]]] = {}

    def _load(self) -> RouterPersistedState:
        if self.state_path is None or not self.state_path.exists():
            return RouterPersistedState()
        try:
            raw = json.loads(self.state_path.read_text(encoding="utf-8"))
            return RouterPersistedState.model_validate(raw)
        except Exception as exc:
            logger.warning("Failed to load LLM router state %s, starting fresh: %s", self.state_path, exc)
            return RouterPersistedState()

    def save(self) -> None:
        if self.state_path is None:
            return
        self._state.updated_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        try:
            atomic_write_json(self.state_path, self._state.model_dump())
        except Exception as exc:
            logger.warning("Failed to persist LLM router state %s: %s", self.state_path, exc)

    def _model_state(self, model_id: str) -> ModelRuntimeState:
        st = self._state.models.get(model_id)
        if st is None:
            st = ModelRuntimeState()
            self._state.models[model_id] = st
        return st

    def _sync_window(self, model_id: str, now_utc: datetime, policy: ResetPolicy) -> ModelRuntimeState:
        """Auto-reset local daily count & expired exhaustion when crossing a reset window."""
        st = self._model_state(model_id)
        window_id, _ = compute_reset_window(now_utc, policy)
        changed = False

        if st.rpd_window_id != window_id:
            st.rpd_window_id = window_id
            st.requests_today = 0
            changed = True

        exh_dt = _parse_iso_utc(st.exhausted_until_iso)
        if exh_dt is not None and _ensure_utc(now_utc) >= exh_dt:
            st.exhausted_until_iso = None
            changed = True

        cd_dt = _parse_iso_utc(st.cooldown_until_iso)
        if cd_dt is not None and _ensure_utc(now_utc) >= cd_dt:
            st.cooldown_until_iso = None
            changed = True

        if changed:
            self.save()
        return st

    def get_pool_cursor(self, pool_name: str) -> int:
        return int(self._state.pool_cursors.get(pool_name, 0))

    def set_pool_cursor(self, pool_name: str, cursor: int) -> None:
        self._state.pool_cursors[pool_name] = int(cursor)
        self.save()

    def is_in_cooldown(self, model_id: str, now_utc: datetime, policy: ResetPolicy) -> bool:
        st = self._sync_window(model_id, now_utc, policy)
        cd_dt = _parse_iso_utc(st.cooldown_until_iso)
        return cd_dt is not None and _ensure_utc(now_utc) < cd_dt

    def cooldown_remaining_sec(self, model_id: str, now_utc: datetime, policy: ResetPolicy) -> int:
        st = self._sync_window(model_id, now_utc, policy)
        cd_dt = _parse_iso_utc(st.cooldown_until_iso)
        if cd_dt is None:
            return 0
        return max(0, int((cd_dt - _ensure_utc(now_utc)).total_seconds()))

    def is_exhausted(
        self,
        model_id: str,
        *,
        rpd_limit: int | None,
        now_utc: datetime,
        policy: ResetPolicy,
    ) -> bool:
        st = self._sync_window(model_id, now_utc, policy)
        exh_dt = _parse_iso_utc(st.exhausted_until_iso)
        if exh_dt is not None and _ensure_utc(now_utc) < exh_dt:
            return True
        if rpd_limit is not None and rpd_limit > 0 and st.requests_today >= rpd_limit:
            return True
        return False

    def exhausted_until_iso(self, model_id: str, now_utc: datetime, policy: ResetPolicy) -> str | None:
        st = self._sync_window(model_id, now_utc, policy)
        exh_dt = _parse_iso_utc(st.exhausted_until_iso)
        if exh_dt is not None and _ensure_utc(now_utc) < exh_dt:
            return st.exhausted_until_iso
        return None

    def requests_today(self, model_id: str, now_utc: datetime, policy: ResetPolicy) -> int:
        return self._sync_window(model_id, now_utc, policy).requests_today

    def remaining_rpd(
        self, model_id: str, *, rpd_limit: int | None, now_utc: datetime, policy: ResetPolicy
    ) -> int | None:
        st = self._sync_window(model_id, now_utc, policy)
        exh_dt = _parse_iso_utc(st.exhausted_until_iso)
        if exh_dt is not None and _ensure_utc(now_utc) < exh_dt:
            return 0
        if rpd_limit is None:
            return None
        return max(0, int(rpd_limit) - int(st.requests_today))

    def minute_usage(self, model_id: str, now_utc: datetime) -> tuple[int, int]:
        """Return `(requests_last_60s, tokens_last_60s)` from ephemeral sliding window."""
        now_ts = _ensure_utc(now_utc).timestamp()
        cutoff = now_ts - 60.0
        hits = [(ts, tok) for ts, tok in self._minute_hits.get(model_id, []) if ts >= cutoff]
        self._minute_hits[model_id] = hits
        return len(hits), sum(tok for _, tok in hits)

    def record_success(
        self,
        model_id: str,
        *,
        estimated_tokens: int,
        now_utc: datetime,
        policy: ResetPolicy,
    ) -> int:
        utc_now = _ensure_utc(now_utc)
        st = self._sync_window(model_id, utc_now, policy)
        st.requests_today += 1
        st.cooldown_until_iso = None
        st.last_error = None
        st.last_used_iso = utc_now.isoformat(timespec="seconds")
        self._minute_hits.setdefault(model_id, []).append((utc_now.timestamp(), max(1, int(estimated_tokens))))
        self.save()
        return st.requests_today

    def mark_cooldown(
        self,
        model_id: str,
        *,
        cooldown_sec: float,
        error: str,
        now_utc: datetime,
        policy: ResetPolicy,
    ) -> datetime:
        utc_now = _ensure_utc(now_utc)
        st = self._sync_window(model_id, utc_now, policy)
        until = utc_now + timedelta(seconds=max(1.0, float(cooldown_sec)))
        st.cooldown_until_iso = until.isoformat(timespec="seconds")
        st.last_error = str(error)[:220]
        self.save()
        return until

    def mark_exhausted_until_reset(
        self,
        model_id: str,
        *,
        error: str,
        now_utc: datetime,
        policy: ResetPolicy,
    ) -> datetime:
        utc_now = _ensure_utc(now_utc)
        st = self._sync_window(model_id, utc_now, policy)
        _, next_reset_utc = compute_reset_window(utc_now, policy)
        st.exhausted_until_iso = next_reset_utc.isoformat(timespec="seconds")
        st.cooldown_until_iso = None
        st.last_error = str(error)[:220]
        self.save()
        return next_reset_utc

    def clear_all(self) -> None:
        self._state = RouterPersistedState()
        self._minute_hits.clear()
        self.save()

    def get_model_status(
        self,
        model_id: str,
        *,
        rpd_limit: int | None,
        now_utc: datetime,
        policy: ResetPolicy,
    ) -> dict[str, Any]:
        st = self._sync_window(model_id, now_utc, policy)
        _, next_reset_utc = compute_reset_window(now_utc, policy)
        cd_rem = self.cooldown_remaining_sec(model_id, now_utc, policy)
        exh = self.is_exhausted(model_id, rpd_limit=rpd_limit, now_utc=now_utc, policy=policy)
        req_m, tok_m = self.minute_usage(model_id, now_utc)
        return {
            "status": "exhausted" if exh else ("cooldown" if cd_rem > 0 else "ready"),
            "requests_today": st.requests_today,
            "remaining_rpd": self.remaining_rpd(
                model_id, rpd_limit=rpd_limit, now_utc=now_utc, policy=policy
            ),
            "rpd_limit": rpd_limit,
            "requests_last_min": req_m,
            "tokens_last_min": tok_m,
            "cooldown_remaining_sec": cd_rem,
            "exhausted_until_utc": st.exhausted_until_iso if exh else None,
            "next_reset_utc": next_reset_utc.isoformat(timespec="seconds"),
            "last_used_utc": st.last_used_iso,
            "last_error": st.last_error,
        }
