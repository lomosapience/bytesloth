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


RECENT_OUTCOMES_LIMIT = 20


def classify_failure_category(error: str) -> str:
    """Bucket provider errors into compact reliability categories."""
    low = (error or "").lower()
    if any(tok in low for tok in ("timeout", "timed out", "deadline_exceeded", "504")):
        return "timeout"
    if any(
        tok in low
        for tok in (
            "429",
            "rate limit",
            "rate_limit",
            "quota",
            "resource_exhausted",
            "too many requests",
        )
    ):
        return "rate_limit"
    if any(
        tok in low
        for tok in (
            "validationerror",
            "json",
            "schema",
            "empty model response",
            "malformed json",
        )
    ):
        return "validation"
    if any(
        tok in low
        for tok in ("500", "502", "503", "unavailable", "overloaded", "high demand", "internal")
    ):
        return "server_error"
    return "other"


class ModelRuntimeState(BaseModel):
    """Persisted per-model circuit-breaker, local RPD counter, and reliability telemetry."""

    cooldown_until_iso: str | None = None
    exhausted_until_iso: str | None = None
    rpd_window_id: str = ""
    requests_today: int = 0
    tokens_today: int = 0
    input_tokens_today: int = 0
    output_tokens_today: int = 0
    thought_tokens_today: int = 0
    total_tokens_est: int = 0
    last_input_tokens: int | None = None
    last_output_tokens: int | None = None
    last_thought_tokens: int | None = None
    last_total_tokens: int | None = None
    last_usage_source: str | None = None
    provider_reported_calls: int = 0
    estimated_calls: int = 0
    last_error: str | None = None
    last_used_iso: str | None = None
    verified_ok: bool | None = None
    verified_at_iso: str | None = None
    verified_error: str | None = None
    total_successes: int = 0
    total_failures: int = 0
    consecutive_failures: int = 0
    failure_counts: dict[str, int] = Field(default_factory=dict)
    recent_outcomes: list[int] = Field(default_factory=list)
    avg_latency_ms: float | None = None
    last_latency_ms: int | None = None
    last_failure_iso: str | None = None
    last_failure_error: str | None = None


class PoolLastSuccess(BaseModel):
    """Latest successfully routed model call for a pool."""

    model_id: str
    provider: str = ""
    resolved_pool: str = ""
    timestamp_utc: str = ""
    latency_ms: int | None = None
    tokens: int | None = None
    usage_source: str | None = None


class RouterPersistedState(BaseModel):
    """Top-level JSON state file surviving Raspberry Pi reboots."""

    version: int = 1
    updated_at: str = ""
    pool_cursors: dict[str, int] = Field(default_factory=dict)
    pool_last_success: dict[str, PoolLastSuccess] = Field(default_factory=dict)
    models: dict[str, ModelRuntimeState] = Field(default_factory=dict)
    discovered_probes: dict[str, dict[str, Any]] = Field(default_factory=dict)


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
            st.tokens_today = 0
            st.input_tokens_today = 0
            st.output_tokens_today = 0
            st.thought_tokens_today = 0
            changed = True

        exh_dt = _parse_iso_utc(st.exhausted_until_iso)
        if exh_dt is not None and _ensure_utc(now_utc) >= exh_dt:
            st.exhausted_until_iso = None
            if st.verified_ok is not False:
                st.last_error = None
            changed = True

        cd_dt = _parse_iso_utc(st.cooldown_until_iso)
        if cd_dt is not None and _ensure_utc(now_utc) >= cd_dt:
            st.cooldown_until_iso = None
            if st.verified_ok is not False:
                st.last_error = None
            changed = True

        if changed:
            self.save()
        return st

    def get_pool_cursor(self, pool_name: str) -> int:
        return int(self._state.pool_cursors.get(pool_name, 0))

    def set_pool_cursor(self, pool_name: str, cursor: int) -> None:
        self._state.pool_cursors[pool_name] = int(cursor)
        self.save()

    def record_pool_success(
        self,
        pool_name: str,
        *,
        model_id: str,
        provider: str = "",
        resolved_pool: str = "",
        now_utc: datetime,
        latency_ms: int | None = None,
        tokens: int | None = None,
        usage_source: str | None = None,
    ) -> None:
        """Persist the latest successfully routed model call for `pool_name`."""
        utc_now = _ensure_utc(now_utc)
        self._state.pool_last_success[pool_name] = PoolLastSuccess(
            model_id=model_id,
            provider=provider,
            resolved_pool=resolved_pool or pool_name,
            timestamp_utc=utc_now.isoformat(timespec="seconds"),
            latency_ms=int(latency_ms) if latency_ms is not None else None,
            tokens=int(tokens) if tokens is not None else None,
            usage_source=usage_source,
        )
        self.save()

    def get_pool_last_success(self, pool_name: str) -> dict[str, Any] | None:
        entry = self._state.pool_last_success.get(pool_name)
        return entry.model_dump() if entry is not None else None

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

    @staticmethod
    def _extract_consumed_usage(consumed_usage: Any) -> dict[str, Any] | None:
        """Normalize a `TokenUsage` instance or dict into fields for `_apply_consumed_usage`."""
        if consumed_usage is None:
            return None
        if isinstance(consumed_usage, dict):
            req_n = int(consumed_usage.get("upstream_requests", 0) or 0)
            tot = int(consumed_usage.get("total_tokens", 0) or 0)
            if req_n <= 0 and tot <= 0:
                return None
            return {
                "total_tokens": tot,
                "input_tokens": consumed_usage.get("input_tokens"),
                "output_tokens": consumed_usage.get("output_tokens"),
                "thought_tokens": int(consumed_usage.get("thought_tokens", 0) or 0),
                "usage_source": str(consumed_usage.get("source") or "estimated"),
                "request_count": max(1, req_n),
            }
        req_n = int(getattr(consumed_usage, "upstream_requests", 0) or 0)
        tot = int(getattr(consumed_usage, "total_tokens", 0) or 0)
        if req_n <= 0 and tot <= 0:
            return None
        return {
            "total_tokens": tot,
            "input_tokens": getattr(consumed_usage, "input_tokens", None),
            "output_tokens": getattr(consumed_usage, "output_tokens", None),
            "thought_tokens": int(getattr(consumed_usage, "thought_tokens", 0) or 0),
            "usage_source": str(getattr(consumed_usage, "source", "estimated") or "estimated"),
            "request_count": max(1, req_n),
        }

    def _apply_consumed_usage(
        self,
        model_id: str,
        st: ModelRuntimeState,
        *,
        utc_now: datetime,
        total_tokens: int,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
        thought_tokens: int = 0,
        usage_source: str = "estimated",
        request_count: int = 1,
    ) -> None:
        req_n = max(1, int(request_count))
        tot = max(1, int(total_tokens))
        src = "provider" if usage_source == "provider" else "estimated"
        st.requests_today += req_n
        st.tokens_today += tot
        st.total_tokens_est += tot
        if input_tokens is not None:
            in_tok = max(0, int(input_tokens))
            st.input_tokens_today += in_tok
            st.last_input_tokens = in_tok
        else:
            st.last_input_tokens = None
        if output_tokens is not None:
            out_tok = max(0, int(output_tokens))
            st.output_tokens_today += out_tok
            st.last_output_tokens = out_tok
        else:
            st.last_output_tokens = None
        th_tok = max(0, int(thought_tokens))
        st.thought_tokens_today += th_tok
        st.last_thought_tokens = th_tok
        st.last_total_tokens = tot
        st.last_usage_source = src
        if src == "provider":
            st.provider_reported_calls += 1
        else:
            st.estimated_calls += 1
        now_ts = utc_now.timestamp()
        hits = self._minute_hits.setdefault(model_id, [])
        hits.append((now_ts, tot))
        for _ in range(req_n - 1):
            hits.append((now_ts, 0))

    def record_success(
        self,
        model_id: str,
        *,
        estimated_tokens: int,
        now_utc: datetime,
        policy: ResetPolicy,
        latency_ms: int | None = None,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
        thought_tokens: int = 0,
        usage_source: str = "estimated",
        request_count: int = 1,
    ) -> int:
        utc_now = _ensure_utc(now_utc)
        st = self._sync_window(model_id, utc_now, policy)
        now_iso = utc_now.isoformat(timespec="seconds")
        self._apply_consumed_usage(
            model_id,
            st,
            utc_now=utc_now,
            total_tokens=estimated_tokens,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            thought_tokens=thought_tokens,
            usage_source=usage_source,
            request_count=request_count,
        )
        st.cooldown_until_iso = None
        st.last_error = None
        st.last_used_iso = now_iso
        st.verified_ok = True
        st.verified_at_iso = now_iso
        st.verified_error = None
        st.total_successes += 1
        st.consecutive_failures = 0
        st.recent_outcomes = [*st.recent_outcomes, 1][-RECENT_OUTCOMES_LIMIT:]
        if latency_ms is not None and latency_ms >= 0:
            lat = int(latency_ms)
            st.last_latency_ms = lat
            st.avg_latency_ms = (
                float(lat)
                if st.avg_latency_ms is None
                else round(st.avg_latency_ms * 0.75 + float(lat) * 0.25, 1)
            )
        self.save()
        return st.requests_today

    def _record_failure_stats(
        self,
        st: ModelRuntimeState,
        *,
        error: str,
        category: str | None,
        utc_now: datetime,
    ) -> None:
        st.total_failures += 1
        st.consecutive_failures += 1
        st.recent_outcomes = [*st.recent_outcomes, 0][-RECENT_OUTCOMES_LIMIT:]
        cat = (category or "").strip() or classify_failure_category(error)
        st.failure_counts[cat] = int(st.failure_counts.get(cat, 0)) + 1
        st.last_failure_iso = utc_now.isoformat(timespec="seconds")
        st.last_failure_error = str(error)[:220]

    def reset_reliability_stats(self, model_id: str | None = None) -> None:
        """Clear historical success/failure telemetry without wiping RPD counters or verification state."""
        targets = (
            [self._state.models[model_id]]
            if model_id is not None and model_id in self._state.models
            else ([] if model_id is not None else list(self._state.models.values()))
        )
        for st in targets:
            st.total_successes = 0
            st.total_failures = 0
            st.consecutive_failures = 0
            st.failure_counts = {}
            st.recent_outcomes = []
            st.avg_latency_ms = None
            st.last_latency_ms = None
            st.last_failure_iso = None
            st.last_failure_error = None
            st.total_tokens_est = 0
            st.last_input_tokens = None
            st.last_output_tokens = None
            st.last_thought_tokens = None
            st.last_total_tokens = None
            st.last_usage_source = None
            st.provider_reported_calls = 0
            st.estimated_calls = 0
        if targets:
            self.save()

    def effective_verified_ok(self, model_id: str) -> bool | None:
        st = self._state.models.get(model_id)
        if st is None:
            return None
        if st.verified_ok is True:
            return True
        if st.verified_ok is False:
            return False
        if st.last_used_iso:
            return True
        return None

    def needs_verification(self, model_id: str) -> bool:
        return self.effective_verified_ok(model_id) is None

    def is_verification_failed(self, model_id: str) -> bool:
        return self.effective_verified_ok(model_id) is False

    def record_verification(
        self,
        model_id: str,
        *,
        ok: bool,
        error: str | None = None,
        now_utc: datetime,
        policy: ResetPolicy | None = None,
        consumed_usage: Any = None,
    ) -> None:
        utc_now = _ensure_utc(now_utc)
        st = (
            self._sync_window(model_id, utc_now, policy)
            if policy is not None
            else self._model_state(model_id)
        )
        st.verified_ok = bool(ok)
        st.verified_at_iso = utc_now.isoformat(timespec="seconds")
        usage_kw = self._extract_consumed_usage(consumed_usage)
        if usage_kw is not None:
            self._apply_consumed_usage(model_id, st, utc_now=utc_now, **usage_kw)
        if ok:
            st.verified_error = None
            st.exhausted_until_iso = None
            st.cooldown_until_iso = None
            st.last_error = None
        else:
            err_msg = str(error or "Smoke test failed")[:220]
            st.verified_error = err_msg
            st.last_error = err_msg
            self._record_failure_stats(st, error=err_msg, category=None, utc_now=utc_now)
        self.save()

    def clear_verification(self, model_id: str) -> None:
        st = self._state.models.get(model_id)
        if st is None:
            return
        st.verified_ok = None
        st.verified_at_iso = None
        st.verified_error = None
        self.save()

    @staticmethod
    def _discovered_key(provider_id: str, model_name: str) -> str:
        return f"{provider_id}::{model_name}"

    def get_discovered_probe(self, provider_id: str, model_name: str) -> dict[str, Any] | None:
        entry = self._state.discovered_probes.get(self._discovered_key(provider_id, model_name))
        return dict(entry) if isinstance(entry, dict) else None

    def record_discovered_probe(
        self,
        provider_id: str,
        model_name: str,
        *,
        ok: bool,
        error: str | None = None,
        latency_ms: int = 0,
        now_utc: datetime,
    ) -> dict[str, Any]:
        utc_now = _ensure_utc(now_utc)
        entry = {
            "provider": provider_id,
            "model_name": model_name,
            "ok": bool(ok),
            "checked_at": utc_now.isoformat(timespec="seconds"),
            "error": str(error)[:220] if error else None,
            "latency_ms": max(0, int(latency_ms)),
        }
        self._state.discovered_probes[self._discovered_key(provider_id, model_name)] = entry
        self.save()
        return dict(entry)

    def list_discovered_probes(self) -> dict[str, dict[str, Any]]:
        return {k: dict(v) for k, v in self._state.discovered_probes.items() if isinstance(v, dict)}

    def mark_cooldown(
        self,
        model_id: str,
        *,
        cooldown_sec: float,
        error: str,
        now_utc: datetime,
        policy: ResetPolicy,
        failure_category: str | None = None,
        consumed_usage: Any = None,
    ) -> datetime:
        utc_now = _ensure_utc(now_utc)
        st = self._sync_window(model_id, utc_now, policy)
        usage_kw = self._extract_consumed_usage(consumed_usage)
        if usage_kw is not None:
            self._apply_consumed_usage(model_id, st, utc_now=utc_now, **usage_kw)
        until = utc_now + timedelta(seconds=max(1.0, float(cooldown_sec)))
        st.cooldown_until_iso = until.isoformat(timespec="seconds")
        st.last_error = str(error)[:220]
        self._record_failure_stats(st, error=error, category=failure_category, utc_now=utc_now)
        self.save()
        return until

    def mark_exhausted_until_reset(
        self,
        model_id: str,
        *,
        error: str,
        now_utc: datetime,
        policy: ResetPolicy,
        failure_category: str | None = None,
        consumed_usage: Any = None,
    ) -> datetime:
        utc_now = _ensure_utc(now_utc)
        st = self._sync_window(model_id, utc_now, policy)
        usage_kw = self._extract_consumed_usage(consumed_usage)
        if usage_kw is not None:
            self._apply_consumed_usage(model_id, st, utc_now=utc_now, **usage_kw)
        _, next_reset_utc = compute_reset_window(utc_now, policy)
        st.exhausted_until_iso = next_reset_utc.isoformat(timespec="seconds")
        st.cooldown_until_iso = None
        st.last_error = str(error)[:220]
        self._record_failure_stats(st, error=error, category=failure_category, utc_now=utc_now)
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
        eff_verified = self.effective_verified_ok(model_id)
        if eff_verified is False:
            status = "unverified_failed"
        elif exh:
            status = "exhausted"
        elif cd_rem > 0:
            status = "cooldown"
        else:
            status = "ready"
        attempts = int(st.total_successes) + int(st.total_failures)
        recent_n = len(st.recent_outcomes)
        recent_ok = sum(1 for x in st.recent_outcomes if x)
        success_rate = round((st.total_successes / attempts) * 100.0, 1) if attempts > 0 else None
        recent_rate = round((recent_ok / recent_n) * 100.0, 1) if recent_n > 0 else None
        failure_rate = round((st.total_failures / attempts) * 100.0, 1) if attempts > 0 else None
        basis = recent_rate if recent_rate is not None else success_rate
        if attempts == 0 or basis is None:
            tier = "untested"
        elif basis >= 95.0:
            tier = "excellent"
        elif basis >= 80.0:
            tier = "good"
        elif basis >= 60.0:
            tier = "fair"
        elif basis >= 35.0:
            tier = "poor"
        elif basis > 0.0:
            tier = "bad"
        else:
            tier = "critical"
        usage_source = st.last_usage_source or (
            "provider"
            if st.provider_reported_calls > 0 and st.estimated_calls == 0
            else "estimated"
        )
        last_usage = (
            {
                "input_tokens": st.last_input_tokens,
                "output_tokens": st.last_output_tokens,
                "thought_tokens": st.last_thought_tokens,
                "total_tokens": st.last_total_tokens,
                "source": st.last_usage_source or "estimated",
            }
            if st.last_total_tokens is not None
            else None
        )
        reliability = {
            "attempts": attempts,
            "successes": int(st.total_successes),
            "failures": int(st.total_failures),
            "consecutive_failures": int(st.consecutive_failures),
            "success_rate_pct": success_rate,
            "failure_rate_pct": failure_rate,
            "recent_attempts": recent_n,
            "recent_success_rate_pct": recent_rate,
            "tier": tier,
            "avg_latency_ms": int(round(st.avg_latency_ms)) if st.avg_latency_ms is not None else None,
            "last_latency_ms": st.last_latency_ms,
            "failure_counts": dict(st.failure_counts),
            "last_failure_utc": st.last_failure_iso,
            "last_failure_error": st.last_failure_error,
            "total_tokens_est": int(st.total_tokens_est),
            "provider_reported_calls": int(st.provider_reported_calls),
            "estimated_calls": int(st.estimated_calls),
            "usage_source": usage_source,
        }
        return {
            "status": status,
            "requests_today": st.requests_today,
            "tokens_today": int(st.tokens_today),
            "input_tokens_today": int(st.input_tokens_today),
            "output_tokens_today": int(st.output_tokens_today),
            "thought_tokens_today": int(st.thought_tokens_today),
            "last_usage": last_usage,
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
            "verified_ok": eff_verified,
            "verified_at_utc": st.verified_at_iso,
            "verified_error": st.verified_error,
            "reliability": reliability,
        }
