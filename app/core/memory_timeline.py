"""Hierarchical Temporal Memory Pyramid (`Hour -> Day -> Week -> Month -> Year`) backed by SQLite JSON + FTS5.

Stores compact nested JSON summaries and full-text search indexes in `./data/soul/timeline.db`
so ByteSloth retains multi-day/week/month/year context on Raspberry Pi Zero 2 W with minimal
RAM overhead and zero extra dependencies.
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
import threading
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, Field

from app.models import sanitize_caption

logger = logging.getLogger(__name__)

TIERS: tuple[str, ...] = ("hour", "day", "week", "month", "year")
RAW_EVENT_RETENTION_DAYS = 14
HOUR_CATCHUP_LOOKBACK_HOURS = 48
DAY_CATCHUP_LOOKBACK_DAYS = 14

_STOPWORDS = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "that",
        "this",
        "from",
        "your",
        "have",
        "just",
        "what",
        "when",
        "where",
        "about",
        "into",
        "over",
        "then",
        "than",
        "they",
        "them",
        "there",
        "here",
        "been",
        "were",
        "will",
        "would",
        "could",
        "should",
        "today",
        "active",
        "idle",
        "plugin",
        "summary",
        "sloth",
        "bytesloth",
    }
)

_TIMELINE_SYSTEM_PROMPT = """You summarize a slice of ByteSloth's lived timeline on a developer's desk in Stockholm.

Rules:
1. Language: strictly English only, plain printable ASCII (NO emojis, NO Unicode symbols).
2. `facts`: 2 to 5 concise, DRY, purely factual bullet strings (<= 140 ASCII chars each). Record concrete events, user chats, weather/transit shifts, matches, habits, and vitals trends WITHOUT persona jokes or filler.
3. `reflection`: 1 to 2 crisp sentences (<= 220 ASCII chars total) capturing the vibe/lesson in ByteSloth's dry cyber-sloth voice. Avoid repeating candle/hygge cliches.
4. `topics`: 2 to 6 short lowercase topic keywords (e.g. `black_coffee`, `stockholm_transit`, `barca`, `tarantino`, `late_coding`).
5. `mood`: single lowercase English word (e.g. `focused`, `cozy`, `wired`, `tired`, `upbeat`).
6. Base every fact strictly on the provided events or child period facts — NEVER invent events.
"""


class TimelineSummaryOutput(BaseModel):
    """Gemini-safe structured summary output returned by the LLM router for one closed period."""

    facts: list[str]
    reflection: str
    topics: list[str]
    mood: str


class TimelineNodePayload(BaseModel):
    """Nested JSON document stored inside `timeline_nodes.payload_json`."""

    facts: list[str] = Field(default_factory=list)
    reflection: str = ""
    topics: list[str] = Field(default_factory=list)
    top_plugins: list[str] = Field(default_factory=list)
    vitals: dict[str, Any] = Field(default_factory=dict)
    source_keys: list[str] = Field(default_factory=list)


class TimelineNode(BaseModel):
    """One hierarchical summary node keyed by `(tier, period_key)`."""

    tier: str
    period_key: str
    parent_key: str | None = None
    started_at: str
    ended_at: str
    mood: str = "idle"
    source_count: int = 0
    model_used: str = ""
    payload: TimelineNodePayload = Field(default_factory=TimelineNodePayload)
    created_at: str = ""
    updated_at: str = ""


# ---- Timezone & Period Key Helpers ----


def _resolve_tz(tz_name: str) -> ZoneInfo:
    try:
        return ZoneInfo(tz_name or "Europe/Stockholm")
    except ZoneInfoNotFoundError:
        return ZoneInfo("UTC")


def _ensure_local(dt: datetime | None, tz: ZoneInfo) -> datetime:
    if dt is None:
        return datetime.now(tz)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=tz)
    return dt.astimezone(tz)


def format_hour_key(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H")


def format_day_key(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%d")


def format_week_key(dt: datetime) -> str:
    iso = dt.isocalendar()
    return f"{iso.year}-W{iso.week:02d}"


def format_month_key(dt: datetime) -> str:
    return dt.strftime("%Y-%m")


def format_year_key(dt: datetime) -> str:
    return dt.strftime("%Y")


def hour_bounds(hour_key: str, tz: ZoneInfo) -> tuple[str, str, str]:
    start = datetime.strptime(hour_key, "%Y-%m-%dT%H").replace(tzinfo=tz)
    end = start + timedelta(hours=1)
    return (
        start.isoformat(timespec="seconds"),
        end.isoformat(timespec="seconds"),
        format_day_key(start),
    )


def day_bounds(day_key: str, tz: ZoneInfo) -> tuple[str, str, str]:
    d = datetime.strptime(day_key, "%Y-%m-%d").date()
    start = datetime.combine(d, time.min, tzinfo=tz)
    end = start + timedelta(days=1)
    return (
        start.isoformat(timespec="seconds"),
        end.isoformat(timespec="seconds"),
        format_week_key(start),
    )


def week_bounds(week_key: str, tz: ZoneInfo) -> tuple[str, str, str]:
    year_str, wk_str = week_key.split("-W", 1)
    monday = datetime.fromisocalendar(int(year_str), int(wk_str), 1).date()
    thursday = monday + timedelta(days=3)
    start = datetime.combine(monday, time.min, tzinfo=tz)
    end = start + timedelta(days=7)
    return (
        start.isoformat(timespec="seconds"),
        end.isoformat(timespec="seconds"),
        thursday.strftime("%Y-%m"),
    )


def month_bounds(month_key: str, tz: ZoneInfo) -> tuple[str, str, str]:
    year_str, mon_str = month_key.split("-", 1)
    y, m = int(year_str), int(mon_str)
    start = datetime(y, m, 1, 0, 0, 0, tzinfo=tz)
    end = datetime(y + 1, 1, 1, 0, 0, 0, tzinfo=tz) if m == 12 else datetime(y, m + 1, 1, 0, 0, 0, tzinfo=tz)
    return (
        start.isoformat(timespec="seconds"),
        end.isoformat(timespec="seconds"),
        f"{y:04d}",
    )


def year_bounds(year_key: str, tz: ZoneInfo) -> tuple[str, str, None]:
    y = int(year_key)
    start = datetime(y, 1, 1, 0, 0, 0, tzinfo=tz)
    end = datetime(y + 1, 1, 1, 0, 0, 0, tzinfo=tz)
    return (start.isoformat(timespec="seconds"), end.isoformat(timespec="seconds"), None)


_PARENT_TIER: dict[str, str | None] = {
    "hour": "day",
    "day": "week",
    "week": "month",
    "month": "year",
    "year": None,
}
_CHILD_TIER: dict[str, str | None] = {
    "year": "month",
    "month": "week",
    "week": "day",
    "day": "hour",
    "hour": None,
}


def _parent_key_for(tier: str, period_key: str, tz: ZoneInfo) -> str | None:
    try:
        if tier == "hour":
            return hour_bounds(period_key, tz)[2]
        if tier == "day":
            return day_bounds(period_key, tz)[2]
        if tier == "week":
            return week_bounds(period_key, tz)[2]
        if tier == "month":
            return month_bounds(period_key, tz)[2]
    except Exception:
        return None
    return None


def _format_period_label(tier: str, period_key: str, tz: ZoneInfo) -> str:
    try:
        if tier == "year":
            return period_key
        if tier == "month":
            return datetime.strptime(period_key, "%Y-%m").strftime("%B %Y")
        if tier == "week":
            year_str, wk_str = period_key.split("-W", 1)
            monday = datetime.fromisocalendar(int(year_str), int(wk_str), 1).date()
            sunday = monday + timedelta(days=6)
            return f"Week {int(wk_str):02d} · {monday.strftime('%b %d')} - {sunday.strftime('%b %d')}"
        if tier == "day":
            return datetime.strptime(period_key, "%Y-%m-%d").strftime("%a, %b %d")
        if tier == "hour":
            start = datetime.strptime(period_key, "%Y-%m-%dT%H").replace(tzinfo=tz)
            end = start + timedelta(hours=1)
            return f"{start.strftime('%H:00')} - {end.strftime('%H:00')}"
    except (ValueError, IndexError):
        pass
    return period_key


def build_safe_fts_query(raw_text: str, max_terms: int = 6) -> str:
    """Convert arbitrary user or context text into a safe FTS5 prefix OR query."""
    tokens = re.findall(r"[A-Za-z0-9_]+", str(raw_text or "").lower())
    chosen: list[str] = []
    seen: set[str] = set()
    for tok in tokens:
        clean = tok.strip("_")
        if len(clean) < 3 or clean in _STOPWORDS or clean in seen:
            continue
        seen.add(clean)
        chosen.append(f'"{clean}"*')
        if len(chosen) >= max_terms:
            break
    return " OR ".join(chosen)


def _clean_topic_tag(raw: str) -> str:
    slug = sanitize_caption(str(raw or ""), max_length=36).lower()
    slug = re.sub(r"[^a-z0-9_]+", "_", slug).strip("_")
    return slug[:32]


def _clean_mood(raw: str) -> str:
    word = sanitize_caption(str(raw or "idle"), max_length=24).lower()
    token = re.sub(r"[^a-z0-9_-]+", "", word.split(" ")[0] if word else "idle")
    return token or "idle"


def _aggregate_event_metadata(events: list[dict[str, Any]]) -> tuple[list[str], dict[str, Any]]:
    """Compute top plugins and compact vitals summary deterministically from raw event rows."""
    plugin_counts: dict[str, int] = {}
    morale_vals: list[int] = []
    rest_vals: list[int] = []
    stress_vals: list[int] = []
    for ev in events:
        pid = str(ev.get("plugin_id") or "").strip()
        if pid:
            plugin_counts[pid] = plugin_counts.get(pid, 0) + 1
        vitals = ev.get("vitals") or {}
        if isinstance(vitals.get("morale"), (int, float)):
            morale_vals.append(int(vitals["morale"]))
        if isinstance(vitals.get("restfulness"), (int, float)):
            rest_vals.append(int(vitals["restfulness"]))
        if isinstance(vitals.get("stress"), (int, float)):
            stress_vals.append(int(vitals["stress"]))

    top_plugins = [
        k for k, _ in sorted(plugin_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:4]
    ]
    vitals_summary: dict[str, Any] = {}
    if morale_vals:
        vitals_summary["morale_avg"] = round(sum(morale_vals) / len(morale_vals))
    if rest_vals:
        vitals_summary["restfulness_min"] = min(rest_vals)
    if stress_vals:
        vitals_summary["stress_max"] = max(stress_vals)
    return top_plugins, vitals_summary


def _aggregate_child_metadata(children: list[TimelineNode]) -> tuple[list[str], dict[str, Any]]:
    """Aggregate top plugins and vitals across child summary nodes."""
    plugin_scores: dict[str, int] = {}
    morale_vals: list[int] = []
    rest_vals: list[int] = []
    stress_vals: list[int] = []
    for node in children:
        for idx, pid in enumerate(node.payload.top_plugins):
            plugin_scores[pid] = plugin_scores.get(pid, 0) + max(1, 4 - idx)
        v = node.payload.vitals or {}
        if isinstance(v.get("morale_avg"), (int, float)):
            morale_vals.append(int(v["morale_avg"]))
        if isinstance(v.get("restfulness_min"), (int, float)):
            rest_vals.append(int(v["restfulness_min"]))
        if isinstance(v.get("stress_max"), (int, float)):
            stress_vals.append(int(v["stress_max"]))

    top_plugins = [
        k for k, _ in sorted(plugin_scores.items(), key=lambda kv: (-kv[1], kv[0]))[:4]
    ]
    vitals_summary: dict[str, Any] = {}
    if morale_vals:
        vitals_summary["morale_avg"] = round(sum(morale_vals) / len(morale_vals))
    if rest_vals:
        vitals_summary["restfulness_min"] = min(rest_vals)
    if stress_vals:
        vitals_summary["stress_max"] = max(stress_vals)
    return top_plugins, vitals_summary


def _format_node_for_prompt(node: TimelineNode, *, include_reflection: bool = True) -> dict[str, Any]:
    out: dict[str, Any] = {
        "period": node.period_key,
        "mood": node.mood,
        "facts": node.payload.facts[:4],
    }
    if include_reflection and node.payload.reflection:
        out["reflection"] = node.payload.reflection
    if node.payload.topics:
        out["topics"] = node.payload.topics[:5]
    return out


class MemoryTimelineEngine:
    """SQLite-backed nested JSON + FTS5 hierarchical memory pyramid engine."""

    def __init__(self, db_path: Path, *, tz_name: str = "Europe/Stockholm") -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._tz = _resolve_tz(tz_name)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            cur = self._conn.cursor()
            cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA synchronous=NORMAL")
            cur.execute("PRAGMA temp_store=MEMORY")
            cur.execute("PRAGMA cache_size=-2000")
            cur.executescript(
                """
                CREATE TABLE IF NOT EXISTS timeline_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts_iso TEXT NOT NULL,
                    hour_key TEXT NOT NULL,
                    day_key TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    plugin_id TEXT NOT NULL,
                    emotion TEXT NOT NULL,
                    caption TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    memory_note TEXT NOT NULL,
                    payload_json TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_timeline_events_hour
                    ON timeline_events (hour_key, id);
                CREATE INDEX IF NOT EXISTS idx_timeline_events_day
                    ON timeline_events (day_key, id);

                CREATE TABLE IF NOT EXISTS timeline_nodes (
                    tier TEXT NOT NULL,
                    period_key TEXT NOT NULL,
                    parent_key TEXT,
                    started_at TEXT NOT NULL,
                    ended_at TEXT NOT NULL,
                    mood TEXT NOT NULL,
                    source_count INTEGER NOT NULL,
                    model_used TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (tier, period_key)
                );
                CREATE INDEX IF NOT EXISTS idx_timeline_nodes_parent
                    ON timeline_nodes (tier, parent_key, started_at DESC);
                CREATE INDEX IF NOT EXISTS idx_timeline_nodes_recent
                    ON timeline_nodes (tier, started_at DESC);

                CREATE VIRTUAL TABLE IF NOT EXISTS timeline_fts USING fts5(
                    tier UNINDEXED,
                    period_key UNINDEXED,
                    facts_text,
                    reflection_text,
                    topics_text,
                    plugins_text,
                    tokenize='unicode61'
                );
                """
            )
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            try:
                self._conn.close()
            except Exception:
                pass

    def _row_to_node(self, row: sqlite3.Row) -> TimelineNode:
        try:
            payload = TimelineNodePayload.model_validate_json(row["payload_json"])
        except Exception:
            payload = TimelineNodePayload()
        return TimelineNode(
            tier=row["tier"],
            period_key=row["period_key"],
            parent_key=row["parent_key"],
            started_at=row["started_at"],
            ended_at=row["ended_at"],
            mood=row["mood"],
            source_count=int(row["source_count"]),
            model_used=row["model_used"],
            payload=payload,
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def record_event(
        self,
        *,
        event_type: str,
        plugin_id: str,
        emotion: str,
        caption: str,
        summary: str = "",
        memory_note: str = "",
        vitals: dict[str, Any] | None = None,
        now_local: datetime | None = None,
    ) -> None:
        """Append one lightweight raw event row tagged with local hour and day keys."""
        local_dt = _ensure_local(now_local, self._tz)
        hour_key = format_hour_key(local_dt)
        day_key = format_day_key(local_dt)
        payload = {"vitals": dict(vitals or {})}
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO timeline_events (
                    ts_iso, hour_key, day_key, event_type, plugin_id,
                    emotion, caption, summary, memory_note, payload_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    local_dt.isoformat(timespec="seconds"),
                    hour_key,
                    day_key,
                    sanitize_caption(event_type or "thought", max_length=24).lower(),
                    sanitize_caption(plugin_id or "core", max_length=64),
                    sanitize_caption(emotion or "idle", max_length=64),
                    sanitize_caption(caption or "", max_length=120),
                    sanitize_caption(summary or "", max_length=220) if summary else "",
                    sanitize_caption(memory_note or "", max_length=160) if memory_note else "",
                    json.dumps(payload, ensure_ascii=True),
                ),
            )
            self._conn.commit()

    def upsert_node(self, node: TimelineNode) -> TimelineNode:
        """Insert or update a summary node and atomically refresh its FTS5 search document."""
        if node.tier not in TIERS:
            raise ValueError(f"Unsupported timeline tier: {node.tier!r}")
        now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
        existing = self.get_node(node.tier, node.period_key)
        created_at = existing.created_at if existing and existing.created_at else (node.created_at or now_iso)
        updated_at = now_iso
        clean_node = node.model_copy(
            update={"created_at": created_at, "updated_at": updated_at}
        )
        facts_text = " | ".join(clean_node.payload.facts)
        reflection_text = clean_node.payload.reflection
        topics_text = " ".join(clean_node.payload.topics)
        plugins_text = " ".join(clean_node.payload.top_plugins)
        payload_json = clean_node.payload.model_dump_json()

        with self._lock:
            self._conn.execute(
                """
                INSERT INTO timeline_nodes (
                    tier, period_key, parent_key, started_at, ended_at, mood,
                    source_count, model_used, payload_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(tier, period_key) DO UPDATE SET
                    parent_key = excluded.parent_key,
                    started_at = excluded.started_at,
                    ended_at = excluded.ended_at,
                    mood = excluded.mood,
                    source_count = excluded.source_count,
                    model_used = excluded.model_used,
                    payload_json = excluded.payload_json,
                    updated_at = excluded.updated_at
                """,
                (
                    clean_node.tier,
                    clean_node.period_key,
                    clean_node.parent_key,
                    clean_node.started_at,
                    clean_node.ended_at,
                    clean_node.mood,
                    int(clean_node.source_count),
                    clean_node.model_used,
                    payload_json,
                    created_at,
                    updated_at,
                ),
            )
            self._conn.execute(
                "DELETE FROM timeline_fts WHERE tier = ? AND period_key = ?",
                (clean_node.tier, clean_node.period_key),
            )
            self._conn.execute(
                """
                INSERT INTO timeline_fts (
                    tier, period_key, facts_text, reflection_text, topics_text, plugins_text
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    clean_node.tier,
                    clean_node.period_key,
                    facts_text,
                    reflection_text,
                    topics_text,
                    plugins_text,
                ),
            )
            self._conn.commit()
        return clean_node

    def get_node(self, tier: str, period_key: str) -> TimelineNode | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM timeline_nodes WHERE tier = ? AND period_key = ?",
                (tier, period_key),
            ).fetchone()
        return self._row_to_node(row) if row is not None else None

    def list_nodes(
        self,
        *,
        tier: str | None = None,
        parent_key: str | None = None,
        limit: int = 30,
    ) -> list[TimelineNode]:
        clauses: list[str] = []
        params: list[Any] = []
        if tier is not None:
            if tier not in TIERS:
                raise ValueError(f"Unsupported timeline tier: {tier!r}")
            clauses.append("tier = ?")
            params.append(tier)
        if parent_key is not None:
            clauses.append("parent_key = ?")
            params.append(parent_key)

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"""
            SELECT * FROM timeline_nodes
            {where_sql}
            ORDER BY started_at DESC, period_key DESC
            LIMIT ?
        """
        params.append(max(1, min(100, int(limit))))
        with self._lock:
            rows = self._conn.execute(sql, tuple(params)).fetchall()
        return [self._row_to_node(r) for r in rows]

    def search(
        self,
        query: str,
        *,
        tier: str | None = None,
        limit: int = 12,
    ) -> list[dict[str, Any]]:
        """Run sub-millisecond FTS5 search across stored summary facts, reflections, topics, and plugins."""
        if tier is not None and tier not in TIERS:
            raise ValueError(f"Unsupported timeline tier: {tier!r}")
        fts_query = build_safe_fts_query(query)
        if not fts_query:
            return []

        params: list[Any] = [fts_query]
        tier_filter = ""
        if tier is not None:
            tier_filter = "AND n.tier = ?"
            params.append(tier)
        params.append(max(1, min(50, int(limit))))

        sql = f"""
            SELECT n.*, bm25(timeline_fts) AS rank_score
            FROM timeline_fts
            JOIN timeline_nodes AS n
              ON n.tier = timeline_fts.tier AND n.period_key = timeline_fts.period_key
            WHERE timeline_fts MATCH ?
            {tier_filter}
            ORDER BY rank_score ASC, n.started_at DESC
            LIMIT ?
        """
        with self._lock:
            try:
                rows = self._conn.execute(sql, tuple(params)).fetchall()
            except sqlite3.OperationalError as exc:
                logger.debug("Timeline FTS query skipped (%r): %s", fts_query, exc)
                return []

        results: list[dict[str, Any]] = []
        for r in rows:
            node = self._row_to_node(r)
            item = node.model_dump()
            item["rank"] = round(float(r["rank_score"]), 4)
            results.append(item)
        return results

    def get_stats(self) -> dict[str, Any]:
        counts: dict[str, int] = {t: 0 for t in TIERS}
        latest: dict[str, str] = {}
        with self._lock:
            for row in self._conn.execute(
                "SELECT tier, COUNT(*) AS cnt, MAX(period_key) AS latest_key FROM timeline_nodes GROUP BY tier"
            ).fetchall():
                t = str(row["tier"])
                if t in counts:
                    counts[t] = int(row["cnt"])
                    if row["latest_key"]:
                        latest[t] = str(row["latest_key"])
            ev_row = self._conn.execute("SELECT COUNT(*) AS cnt FROM timeline_events").fetchone()
            total_events = int(ev_row["cnt"]) if ev_row is not None else 0

        size_kb = 0
        try:
            if self.db_path.exists():
                size_kb = max(1, int(self.db_path.stat().st_size / 1024))
        except Exception:
            size_kb = 0

        return {
            "counts_by_tier": counts,
            "total_nodes": sum(counts.values()),
            "total_events": total_events,
            "latest_by_tier": latest,
            "db_size_kb": size_kb,
        }

    def list_tree_level(
        self,
        *,
        tier: str = "year",
        parent_key: str | None = None,
    ) -> dict[str, Any]:
        """Return one lazy-loaded hierarchy level (`year -> month -> week -> day -> hour`) newest-first."""
        if tier not in TIERS:
            raise ValueError(f"Unsupported timeline tier: {tier!r}")

        keys_by_tier: dict[str, set[str]] = {t: set() for t in TIERS}
        summarized_keys_by_tier: dict[str, set[str]] = {t: set() for t in TIERS}
        children_map: dict[tuple[str, str], set[str]] = {}

        def _register_lineage(
            start_tier: str,
            start_key: str,
            explicit_parent: str | None = None,
        ) -> None:
            cur_tier: str | None = start_tier
            cur_key: str | None = start_key
            while cur_tier in TIERS and cur_key:
                keys_by_tier[cur_tier].add(cur_key)
                p_tier = _PARENT_TIER[cur_tier]
                if not p_tier:
                    break
                p_key = (
                    explicit_parent
                    if cur_tier == start_tier and explicit_parent
                    else _parent_key_for(cur_tier, cur_key, self._tz)
                )
                if not p_key:
                    break
                children_map.setdefault((p_tier, p_key), set()).add(cur_key)
                cur_tier, cur_key = p_tier, p_key

        with self._lock:
            node_rows = self._conn.execute(
                "SELECT tier, period_key, parent_key FROM timeline_nodes"
            ).fetchall()
            hour_ev_rows = self._conn.execute(
                "SELECT hour_key, COUNT(*) AS cnt FROM timeline_events GROUP BY hour_key"
            ).fetchall()

            hour_event_counts: dict[str, int] = {
                str(r["hour_key"]): int(r["cnt"])
                for r in hour_ev_rows
                if r["hour_key"]
            }

            for row in node_rows:
                row_tier = str(row["tier"])
                row_key = str(row["period_key"])
                if row_tier not in TIERS or not row_key:
                    continue
                summarized_keys_by_tier[row_tier].add(row_key)
                _register_lineage(
                    row_tier,
                    row_key,
                    str(row["parent_key"]) if row["parent_key"] else None,
                )

            for hk in hour_event_counts:
                _register_lineage("hour", hk)

            if tier == "year":
                selected_keys = sorted(keys_by_tier["year"], reverse=True)
            elif parent_key:
                p_tier = _PARENT_TIER[tier]
                selected_keys = sorted(
                    children_map.get((p_tier, parent_key), set()) if p_tier else set(),
                    reverse=True,
                )
            else:
                selected_keys = sorted(keys_by_tier[tier], reverse=True)

            summarized_selected = [
                pk for pk in selected_keys if pk in summarized_keys_by_tier[tier]
            ]
            nodes_by_key: dict[str, TimelineNode] = {}
            if summarized_selected:
                placeholders = ",".join("?" for _ in summarized_selected)
                full_rows = self._conn.execute(
                    f"SELECT * FROM timeline_nodes WHERE tier = ? AND period_key IN ({placeholders})",
                    (tier, *summarized_selected),
                ).fetchall()
                for full_row in full_rows:
                    node = self._row_to_node(full_row)
                    nodes_by_key[node.period_key] = node

            recent_events_by_hour: dict[str, list[dict[str, str]]] = {}
            if tier == "hour":
                for pk in selected_keys:
                    if pk in summarized_keys_by_tier["hour"]:
                        continue
                    ev_rows = self._conn.execute(
                        """
                        SELECT ts_iso, event_type, plugin_id, emotion, caption, memory_note
                        FROM timeline_events
                        WHERE hour_key = ?
                        ORDER BY id DESC
                        LIMIT 8
                        """,
                        (pk,),
                    ).fetchall()
                    recent_events_by_hour[pk] = [
                        {
                            "ts_iso": str(er["ts_iso"]),
                            "event_type": str(er["event_type"]),
                            "plugin_id": str(er["plugin_id"]),
                            "emotion": str(er["emotion"]),
                            "caption": str(er["caption"]),
                            "memory_note": str(er["memory_note"] or ""),
                        }
                        for er in ev_rows
                    ]

        child_tier = _CHILD_TIER[tier]
        items: list[dict[str, Any]] = []
        for pk in selected_keys:
            node = nodes_by_key.get(pk)
            summarized = node is not None
            item_parent = (
                node.parent_key
                if node is not None and node.parent_key
                else (parent_key or _parent_key_for(tier, pk, self._tz))
            )
            summary_obj: dict[str, Any] | None = None
            if node is not None:
                summary_obj = {
                    "mood": node.mood,
                    "source_count": node.source_count,
                    "model_used": node.model_used,
                    "facts": list(node.payload.facts),
                    "reflection": node.payload.reflection,
                    "topics": list(node.payload.topics),
                    "top_plugins": list(node.payload.top_plugins),
                    "vitals": dict(node.payload.vitals),
                    "updated_at": node.updated_at,
                }
            child_count = len(children_map.get((tier, pk), set())) if child_tier else 0
            items.append(
                {
                    "tier": tier,
                    "period_key": pk,
                    "parent_key": item_parent,
                    "label": _format_period_label(tier, pk, self._tz),
                    "summarized": summarized,
                    "child_tier": child_tier,
                    "child_count": child_count,
                    "event_count": hour_event_counts.get(pk, 0) if tier == "hour" else 0,
                    "summary": summary_obj,
                    "recent_events": recent_events_by_hour.get(pk, []) if not summarized and tier == "hour" else [],
                }
            )

        return {
            "tier": tier,
            "parent_key": parent_key,
            "items": items,
            "stats": self.get_stats(),
        }

    def prune_old_events(self, cutoff_day_key: str) -> int:
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM timeline_events WHERE day_key < ?",
                (cutoff_day_key,),
            )
            self._conn.commit()
            return int(cur.rowcount or 0)

    def build_pyramid_context(
        self,
        *,
        query_text: str = "",
        detail: str = "compact",
    ) -> dict[str, Any]:
        """Return a token-bounded hierarchical memory slice + FTS5 recalled past moments."""
        if detail == "none":
            return {}
        is_full = detail == "full"
        is_minimal = detail == "minimal"
        if is_full:
            tier_limits = {"hour": 5, "day": 4, "week": 2, "month": 2, "year": 2}
        elif is_minimal:
            tier_limits = {"hour": 2, "day": 2}
        else:
            tier_limits = {"hour": 4, "day": 3, "week": 2}
        pyramid: dict[str, list[dict[str, Any]]] = {}
        seen_keys: set[tuple[str, str]] = set()

        for tier_name, lim in tier_limits.items():
            nodes = self.list_nodes(tier=tier_name, limit=lim)
            if not nodes:
                continue
            pyramid[tier_name] = [
                _format_node_for_prompt(
                    n, include_reflection=False if is_minimal else (is_full or tier_name != "hour")
                )
                for n in nodes
            ]
            for n in nodes:
                seen_keys.add((n.tier, n.period_key))

        recalled: list[dict[str, Any]] = []
        if query_text.strip():
            search_limit = 4 if is_minimal else (12 if is_full else 8)
            recall_cap = 2 if is_minimal else (3 if is_full else 4)
            for hit in self.search(query_text, limit=search_limit):
                key = (hit["tier"], hit["period_key"])
                if key in seen_keys:
                    continue
                seen_keys.add(key)
                payload = hit.get("payload") or {}
                recalled.append(
                    {
                        "tier": hit["tier"],
                        "period": hit["period_key"],
                        "mood": hit.get("mood", "idle"),
                        "facts": (payload.get("facts") or [])[:3],
                        **({"reflection": payload["reflection"]} if payload.get("reflection") else {}),
                    }
                )
                if len(recalled) >= recall_cap:
                    break

        if not pyramid and not recalled:
            return {}

        out: dict[str, Any] = dict(pyramid)
        if recalled:
            out["recalled_past"] = recalled
        return out

    # ---- Catch-Up Discovery & Rollup Summarizer ----

    def _load_hour_events(self, hour_key: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT ts_iso, event_type, plugin_id, emotion, caption, summary, memory_note, payload_json
                FROM timeline_events
                WHERE hour_key = ? AND emotion != 'sleep'
                ORDER BY id ASC
                LIMIT 60
                """,
                (hour_key,),
            ).fetchall()
        out: list[dict[str, Any]] = []
        for r in rows:
            try:
                extra = json.loads(r["payload_json"])
            except Exception:
                extra = {}
            out.append(
                {
                    "ts": r["ts_iso"],
                    "type": r["event_type"],
                    "plugin_id": r["plugin_id"],
                    "emotion": r["emotion"],
                    "caption": r["caption"],
                    "summary": r["summary"],
                    "memory_note": r["memory_note"],
                    "vitals": extra.get("vitals") or {},
                }
            )
        return out

    def _find_pending_hours(self, current_hour_key: str, min_hour_key: str, *, include_current: bool) -> list[str]:
        if include_current:
            sql = """
                SELECT DISTINCT e.hour_key
                FROM timeline_events AS e
                LEFT JOIN timeline_nodes AS n
                  ON n.tier = 'hour' AND n.period_key = e.hour_key
                WHERE e.hour_key <= ?
                  AND e.hour_key >= ?
                  AND e.emotion != 'sleep'
                  AND (n.period_key IS NULL OR e.hour_key = ?)
                ORDER BY e.hour_key ASC
            """
            params = (current_hour_key, min_hour_key, current_hour_key)
        else:
            sql = """
                SELECT DISTINCT e.hour_key
                FROM timeline_events AS e
                LEFT JOIN timeline_nodes AS n
                  ON n.tier = 'hour' AND n.period_key = e.hour_key
                WHERE e.hour_key < ?
                  AND e.hour_key >= ?
                  AND e.emotion != 'sleep'
                  AND n.period_key IS NULL
                ORDER BY e.hour_key ASC
            """
            params = (current_hour_key, min_hour_key)
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        return [str(r["hour_key"]) for r in rows]

    def _find_pending_days(self, current_day_key: str, min_day_key: str) -> list[str]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT DISTINCT child.parent_key AS day_key
                FROM timeline_nodes AS child
                LEFT JOIN timeline_nodes AS d
                  ON d.tier = 'day' AND d.period_key = child.parent_key
                WHERE child.tier = 'hour'
                  AND child.parent_key IS NOT NULL
                  AND child.parent_key < ?
                  AND child.parent_key >= ?
                  AND d.period_key IS NULL
                ORDER BY day_key ASC
                """,
                (current_day_key, min_day_key),
            ).fetchall()
        return [str(r["day_key"]) for r in rows if r["day_key"]]

    def _find_pending_parent_keys(self, child_tier: str, parent_tier: str, current_parent_key: str) -> list[str]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT DISTINCT child.parent_key AS pkey
                FROM timeline_nodes AS child
                LEFT JOIN timeline_nodes AS p
                  ON p.tier = ? AND p.period_key = child.parent_key
                WHERE child.tier = ?
                  AND child.parent_key IS NOT NULL
                  AND child.parent_key < ?
                  AND p.period_key IS NULL
                ORDER BY pkey ASC
                """,
                (parent_tier, child_tier, current_parent_key),
            ).fetchall()
        return [str(r["pkey"]) for r in rows if r["pkey"]]

    async def _summarize_period(
        self,
        router: Any,
        *,
        tier: str,
        period_key: str,
        prompt_data: dict[str, Any],
        pool: str,
        max_output_tokens: int,
    ) -> tuple[TimelineSummaryOutput, str] | None:
        user_prompt = (
            f"Summarize ByteSloth's closed `{tier}` period `{period_key}` from this factual timeline data:\n"
            f"{json.dumps(prompt_data, ensure_ascii=True, indent=2)}"
        )
        res = await router.generate_structured(
            TimelineSummaryOutput,
            system_instruction=_TIMELINE_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            temperature=0.45,
            max_output_tokens=max_output_tokens,
            pool=pool,
        )
        if res is None or getattr(res, "parsed", None) is None:
            logger.warning(
                "Timeline rollup skipped (%s %s, pool=%s): LLM returned no structured summary",
                tier,
                period_key,
                pool,
            )
            return None
        model_label = f"{res.provider_name} [{res.model}]" if res.provider_name else str(res.model)
        return res.parsed, sanitize_caption(model_label, max_length=80)

    def _build_node_from_output(
        self,
        *,
        tier: str,
        period_key: str,
        parent_key: str | None,
        started_at: str,
        ended_at: str,
        out: TimelineSummaryOutput,
        model_used: str,
        source_count: int,
        top_plugins: list[str],
        vitals: dict[str, Any],
        source_keys: list[str],
    ) -> TimelineNode:
        clean_facts = [
            sanitize_caption(f, max_length=140)
            for f in (out.facts or [])[:5]
            if sanitize_caption(f, max_length=140)
        ]
        clean_topics: list[str] = []
        seen_t: set[str] = set()
        for raw_t in (out.topics or [])[:6]:
            tag = _clean_topic_tag(raw_t)
            if tag and tag not in seen_t:
                seen_t.add(tag)
                clean_topics.append(tag)
        return TimelineNode(
            tier=tier,
            period_key=period_key,
            parent_key=parent_key,
            started_at=started_at,
            ended_at=ended_at,
            mood=_clean_mood(out.mood),
            source_count=source_count,
            model_used=model_used,
            payload=TimelineNodePayload(
                facts=clean_facts,
                reflection=sanitize_caption(out.reflection, max_length=220),
                topics=clean_topics,
                top_plugins=top_plugins,
                vitals=vitals,
                source_keys=source_keys,
            ),
        )

    async def _rollup_hour(self, router: Any, hour_key: str) -> TimelineNode | None:
        events = self._load_hour_events(hour_key)
        if not events:
            return None
        top_plugins, vitals_summary = _aggregate_event_metadata(events)
        compact_events = [
            {
                "time": str(ev["ts"])[11:16],
                "type": ev["type"],
                "plugin": ev["plugin_id"],
                "emotion": ev["emotion"],
                "caption": ev["caption"],
                **({"summary": ev["summary"]} if ev["summary"] else {}),
                **({"note": ev["memory_note"]} if ev["memory_note"] else {}),
            }
            for ev in events[-28:]
        ]
        summarized = await self._summarize_period(
            router,
            tier="hour",
            period_key=hour_key,
            prompt_data={"events": compact_events, "vitals": vitals_summary},
            pool="pulse",
            max_output_tokens=280,
        )
        if summarized is None:
            return None
        out, model_used = summarized
        started_at, ended_at, parent_day_key = hour_bounds(hour_key, self._tz)
        node = self._build_node_from_output(
            tier="hour",
            period_key=hour_key,
            parent_key=parent_day_key,
            started_at=started_at,
            ended_at=ended_at,
            out=out,
            model_used=model_used,
            source_count=len(events),
            top_plugins=top_plugins,
            vitals=vitals_summary,
            source_keys=[hour_key],
        )
        saved = self.upsert_node(node)
        logger.info(
            "Timeline rollup saved: hour %s (%d sources, pool=pulse, model=%s, mood=%s)",
            saved.period_key,
            saved.source_count,
            saved.model_used or "unknown",
            saved.mood,
        )
        return saved

    async def _rollup_parent_tier(
        self,
        router: Any,
        *,
        child_tier: str,
        parent_tier: str,
        period_key: str,
        bounds_fn: Any,
        pool: str,
        max_output_tokens: int,
    ) -> TimelineNode | None:
        children = self.list_nodes(tier=child_tier, parent_key=period_key, limit=40)
        if not children:
            return None
        children_asc = sorted(children, key=lambda c: c.period_key)
        top_plugins, vitals_summary = _aggregate_child_metadata(children_asc)
        prompt_children = [
            {
                "period": c.period_key,
                "mood": c.mood,
                "facts": c.payload.facts,
                "topics": c.payload.topics,
                "top_plugins": c.payload.top_plugins,
            }
            for c in children_asc
        ]
        summarized = await self._summarize_period(
            router,
            tier=parent_tier,
            period_key=period_key,
            prompt_data={
                f"{child_tier}_summaries": prompt_children,
                "vitals": vitals_summary,
            },
            pool=pool,
            max_output_tokens=max_output_tokens,
        )
        if summarized is None:
            return None
        out, model_used = summarized
        started_at, ended_at, next_parent_key = bounds_fn(period_key, self._tz)
        node = self._build_node_from_output(
            tier=parent_tier,
            period_key=period_key,
            parent_key=next_parent_key,
            started_at=started_at,
            ended_at=ended_at,
            out=out,
            model_used=model_used,
            source_count=len(children_asc),
            top_plugins=top_plugins,
            vitals=vitals_summary,
            source_keys=[c.period_key for c in children_asc],
        )
        saved = self.upsert_node(node)
        logger.info(
            "Timeline rollup saved: %s %s (%d sources, pool=%s, model=%s, mood=%s)",
            saved.tier,
            saved.period_key,
            saved.source_count,
            pool,
            saved.model_used or "unknown",
            saved.mood,
        )
        return saved

    async def run_catchup(
        self,
        router: Any,
        *,
        now_local: datetime | None = None,
        max_rollups: int = 2,
        include_current_hour: bool = False,
    ) -> dict[str, Any]:
        """Idempotently summarize closed periods bottom-up (`hour -> day -> week -> month -> year`)."""
        if router is None or not router.has_enabled_providers():
            return {"rolled_up": [], "skipped": "no_enabled_providers"}

        local_dt = _ensure_local(now_local, self._tz)
        budget = max(1, min(10, int(max_rollups)))
        rolled_up: list[dict[str, Any]] = []

        # 1. Hour tier (from raw events within lookback window)
        cur_hour = format_hour_key(local_dt)
        min_hour = format_hour_key(local_dt - timedelta(hours=HOUR_CATCHUP_LOOKBACK_HOURS))
        for hk in self._find_pending_hours(cur_hour, min_hour, include_current=include_current_hour):
            if len(rolled_up) >= budget:
                break
            node = await self._rollup_hour(router, hk)
            if node is not None:
                rolled_up.append({"tier": "hour", "period_key": node.period_key, "model": node.model_used})

        # 2. Parent tiers rolled upward strictly from factual child summaries
        tier_chain = (
            ("hour", "day", format_day_key(local_dt), day_bounds, "pulse", 480),
            ("day", "week", format_week_key(local_dt), week_bounds, "smart", 520),
            ("week", "month", format_month_key(local_dt), month_bounds, "evolution", 640),
            ("month", "year", format_year_key(local_dt), year_bounds, "evolution", 760),
        )
        min_day = format_day_key(local_dt - timedelta(days=DAY_CATCHUP_LOOKBACK_DAYS))
        for child_tier, parent_tier, cur_pkey, bfn, pool, max_tok in tier_chain:
            if len(rolled_up) >= budget:
                break
            if parent_tier == "day":
                pending_keys = self._find_pending_days(cur_pkey, min_day)
            else:
                pending_keys = self._find_pending_parent_keys(child_tier, parent_tier, cur_pkey)
            for pkey in pending_keys:
                if len(rolled_up) >= budget:
                    break
                node = await self._rollup_parent_tier(
                    router,
                    child_tier=child_tier,
                    parent_tier=parent_tier,
                    period_key=pkey,
                    bounds_fn=bfn,
                    pool=pool,
                    max_output_tokens=max_tok,
                )
                if node is not None:
                    rolled_up.append(
                        {"tier": parent_tier, "period_key": node.period_key, "model": node.model_used}
                    )

        # Prune raw event rows older than retention window
        cutoff_day = format_day_key(local_dt - timedelta(days=RAW_EVENT_RETENTION_DAYS))
        pruned = self.prune_old_events(cutoff_day)
        if pruned > 0:
            logger.info("Timeline pruned %d raw event(s) older than %s", pruned, cutoff_day)
        return {"rolled_up": rolled_up, "pruned_events": pruned}
