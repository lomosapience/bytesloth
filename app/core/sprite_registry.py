"""Shared, plugin-aware SpriteRegistry for ByteSloth (auto-discovery + cross-plugin reuse).

Automatically scans and indexes lightweight sprite metadata (zero PIL bitmaps held in RAM) from:
  1. `assets/sprites/core/`           -> namespace `core` (shared base moods)
  2. `assets/sprites/<pack_name>/`    -> namespace `<pack_name>` (shared/migrated sprite packs)
  3. `plugins/<plugin_id>/sprites/`   -> namespace `<plugin_id>` (all built-in & Hub plugins)

Each folder may optionally include a `sprites.yaml` or `sprites.json` manifest declaring metadata:
  ```yaml
  pulp_fiction:
    file: "pulp_fiction.png"          # or omit to auto-discover `pulp_fiction/frame_*.png` or `pulp_fiction.png`
    moods: ["cool", "smug"]
    tags: ["tarantino", "suit", "briefcase"]
    description: "Vincent Vega sloth with dark shades and briefcase."
  ```
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

logger = logging.getLogger(__name__)

_TOPIC_SYNONYMS: dict[str, tuple[str, ...]] = {
    "sword": ("kill_bill", "katana", "tarantino"),
    "swords": ("kill_bill", "katana", "tarantino"),
    "samurai": ("kill_bill", "katana", "tarantino"),
    "katana": ("kill_bill", "tarantino"),
    "bride": ("kill_bill", "tarantino"),
    "butch": ("pulp_fiction", "tarantino"),
    "vincent": ("pulp_fiction", "tarantino"),
    "vega": ("pulp_fiction", "tarantino"),
    "royale": ("pulp_fiction", "tarantino"),
    "briefcase": ("pulp_fiction", "tarantino"),
    "tarantino": ("tarantino_fan", "director_qt", "pulp_fiction", "kill_bill"),
    "quentin": ("tarantino_fan", "director_qt"),
    "movie": ("tarantino_fan", "director_qt"),
    "movies": ("tarantino_fan", "director_qt"),
    "film": ("tarantino_fan", "director_qt"),
    "cinema": ("tarantino_fan", "director_qt"),
    "cowboy": ("django", "tarantino_fan"),
    "western": ("django", "tarantino_fan"),
    "lasso": ("django", "tarantino_fan"),
    "hollywood": ("hollywood_1969", "tarantino_fan"),
    "cliff": ("hollywood_1969", "tarantino_fan"),
    "basterds": ("inglourious", "tarantino_fan"),
    "bingo": ("inglourious", "tarantino_fan"),
    "jackie": ("jackie_brown", "tarantino_fan"),
    "reservoir": ("reservoir_dogs", "tarantino_fan"),
    "barca": ("fc_barcelona", "celebrating"),
    "barcelona": ("fc_barcelona", "celebrating"),
    "madrid": ("fc_barcelona", "nervous"),
    "football": ("fc_barcelona",),
    "soccer": ("fc_barcelona",),
    "match": ("fc_barcelona",),
    "goal": ("fc_barcelona", "celebrating"),
    "fika": ("swedish_fika", "fika_cozy", "coffee"),
    "kanelbulle": ("swedish_fika", "fika_eating"),
    "coffee": ("coffee", "idle_coffee", "swedish_fika"),
    "espresso": ("coffee", "idle_coffee"),
    "bus": ("stockholm_transit", "bus_driver"),
    "ferry": ("stockholm_transit", "ferry_pirate", "captain_wheel"),
    "boat": ("stockholm_transit", "ferry_pirate", "captain_wheel"),
    "pirate": ("ferry_pirate", "stockholm_transit"),
    "captain": ("captain_wheel", "stockholm_transit"),
    "metro": ("stockholm_transit", "metro_conductor"),
    "commute": ("stockholm_transit",),
    "space": ("iss_overhead", "stargazing", "space_helmet"),
    "iss": ("iss_overhead", "iss_flyby"),
    "aurora": ("solar_flare", "aurora_watch"),
    "solar": ("solar_flare", "radiation_alert"),
    "guitar": ("daily_hobbies", "guitar_jam"),
    "game": ("daily_hobbies", "console_gaming"),
    "gaming": ("daily_hobbies", "console_gaming"),
    "workout": ("daily_hobbies", "workout_sweat"),
    "gym": ("daily_hobbies", "workout_sweat"),
    "vinyl": ("weekend_dj", "dj_scratch"),
    "music": ("weekend_dj", "vibing"),
    "party": ("birthday_party", "tgif_party"),
    "birthday": ("birthday_party", "birthday_cake"),
    "cake": ("birthday_cake",),
    "santa": ("new_year_santa",),
    "christmas": ("new_year_santa",),
    "security": ("perimeter_defender", "tech_radar"),
    "hack": ("tech_radar", "zero_day_alarm"),
}

_STOP_WORDS: frozenset[str] = frozenset(
    {
        "the", "and", "for", "with", "that", "this", "from", "your", "have", "you",
        "are", "was", "were", "what", "when", "where", "how", "who", "why", "like",
        "just", "about", "into", "some", "more", "very", "here", "there", "today",
        "sloth", "bytesloth", "sprite", "outfit", "screen", "eink", "plugin",
    }
)


def _tokenize_query(text: str) -> set[str]:
    words = {
        w
        for w in re.findall(r"[a-z0-9_]+", (text or "").lower())
        if len(w) >= 3 and w not in _STOP_WORDS
    }
    expanded = set(words)
    for w in words:
        for syn in _TOPIC_SYNONYMS.get(w, ()):
            expanded.add(syn)
            for part in syn.split("_"):
                if len(part) >= 3:
                    expanded.add(part)
    return expanded


def _frame_sort_key(path: Path) -> tuple[int, str]:
    match = re.search(r"(\d+)$", path.stem)
    return (int(match.group(1)) if match else 0, path.name)


def _norm_tokens(raw: Any) -> tuple[str, ...]:
    if isinstance(raw, str):
        items = [tok.strip().lower() for tok in raw.split(",") if tok.strip()]
    elif isinstance(raw, (list, tuple, set)):
        items = [str(tok).strip().lower() for tok in raw if str(tok).strip()]
    else:
        return ()
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return tuple(out)


def parse_sprite_ref(ref: str) -> tuple[str | None, str]:
    """Parse `'tarantino_fan:pulp_fiction'` or `'tarantino_fan/pulp_fiction'` into `(namespace, sprite_id)`."""
    clean = str(ref or "").strip()
    if ":" in clean:
        ns, sid = clean.split(":", 1)
        if ns.strip() and sid.strip():
            return ns.strip(), sid.strip()
    if "/" in clean:
        ns, sid = clean.split("/", 1)
        if ns.strip() and sid.strip():
            return ns.strip(), sid.strip()
    return None, clean


def _load_folder_manifest(sprites_dir: Path) -> dict[str, dict[str, Any]]:
    """Load optional `sprites.yaml` or `sprites.json` inside a sprite directory."""
    for fname in ("sprites.yaml", "sprites.yml", "sprites.json"):
        manifest_path = sprites_dir / fname
        if not manifest_path.is_file():
            continue
        try:
            text = manifest_path.read_text(encoding="utf-8")
            raw = json.loads(text) if fname.endswith(".json") else yaml.safe_load(text)
            if isinstance(raw, dict):
                # Allow either top-level mapping `{sprite_id: {...}}` or `{sprites: {...}}`
                inner = raw.get("sprites") if isinstance(raw.get("sprites"), dict) else raw
                parsed: dict[str, dict[str, Any]] = {}
                for k, v in inner.items():
                    key = str(k).strip()
                    if not key:
                        continue
                    if isinstance(v, dict):
                        parsed[key] = dict(v)
                    elif isinstance(v, str):
                        parsed[key] = {"file": v} if v.lower().endswith(".png") else {"description": v}
                return parsed
        except Exception as exc:
            logger.warning("Failed to parse sprite manifest %s: %s", manifest_path, exc)
    return {}


def _safe_resolve_under(base_dir: Path, rel_path: str) -> Path | None:
    """Resolve `rel_path` strictly inside `base_dir` (blocks path traversal)."""
    clean = str(rel_path or "").strip().lstrip("/")
    if not clean or "\x00" in clean or ".." in Path(clean).parts:
        return None
    base_res = base_dir.resolve()
    target = (base_res / clean).resolve()
    if not target.is_relative_to(base_res):
        return None
    return target


def _discover_frames_for_sprite(
    sprites_dir: Path,
    sprite_id: str,
    meta: dict[str, Any],
    declared_frames: list[str] | None = None,
) -> tuple[Path, ...]:
    """Resolve 1..N ordered PNG frame paths for `sprite_id` inside `sprites_dir`."""
    # 1. Explicit `files:` list in sprites.yaml / sprites.json
    if isinstance(meta.get("files"), list) and meta["files"]:
        paths: list[Path] = []
        for rel in meta["files"]:
            p = _safe_resolve_under(sprites_dir, str(rel))
            if p is not None and p.is_file():
                paths.append(p)
        if paths:
            return tuple(paths)

    # 2. Explicit `file:` entry in sprites.yaml / sprites.json (file OR subdirectory)
    if isinstance(meta.get("file"), str) and meta["file"].strip():
        p = _safe_resolve_under(sprites_dir, meta["file"])
        if p is not None:
            if p.is_file():
                return (p,)
            if p.is_dir():
                found = sorted(
                    (f for f in p.glob("*.png") if not f.name.startswith("_")),
                    key=_frame_sort_key,
                )
                if found:
                    return tuple(found)

    anim_dir = sprites_dir / sprite_id
    # 3. Explicit `frames:` declared in plugin.yaml
    if declared_frames and anim_dir.is_dir():
        resolved = [anim_dir / name for name in declared_frames if (anim_dir / name).is_file()]
        if resolved:
            return tuple(resolved)

    # 4. Multi-frame animation directory `sprites/<sprite_id>/frame_*.png`
    if anim_dir.is_dir():
        discovered = sorted(
            (p for p in anim_dir.glob("*.png") if not p.name.startswith("_")),
            key=_frame_sort_key,
        )
        if discovered:
            return tuple(discovered)

    # 5. Single flat file `sprites/<sprite_id>.png`
    single = sprites_dir / f"{sprite_id}.png"
    if single.is_file():
        return (single,)

    return ()


@dataclass(frozen=True)
class SpriteEntry:
    """Lightweight indexed sprite metadata entry (zero PIL image data in RAM)."""

    namespace: str
    sprite_id: str
    frames: tuple[Path, ...]
    moods: tuple[str, ...] = ()
    tags: tuple[str, ...] = ()
    description: str = ""
    source: str = "plugin"  # "assets_core" | "assets_pack" | "plugin"

    @property
    def qualified_id(self) -> str:
        return f"{self.namespace}:{self.sprite_id}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "qualified_id": self.qualified_id,
            "namespace": self.namespace,
            "sprite_id": self.sprite_id,
            "frame_count": len(self.frames),
            "moods": list(self.moods),
            "tags": list(self.tags),
            "description": self.description,
            "source": self.source,
        }


class SpriteRegistry:
    """Shared, auto-discovering sprite pool across `assets/sprites/` and all loaded plugins."""

    def __init__(
        self,
        assets_sprites_dir: Path | None = None,
        local_sprites_dir: Path | None = None,
    ) -> None:
        self.assets_sprites_dir = assets_sprites_dir
        self.local_sprites_dir = local_sprites_dir
        self._by_qualified: dict[str, SpriteEntry] = {}
        self._by_namespace: dict[str, list[SpriteEntry]] = {}
        self._by_sprite_id: dict[str, list[SpriteEntry]] = {}
        self._by_mood: dict[str, list[SpriteEntry]] = {}
        self._by_tag: dict[str, list[SpriteEntry]] = {}

    def _clear(self) -> None:
        self._by_qualified.clear()
        self._by_namespace.clear()
        self._by_sprite_id.clear()
        self._by_mood.clear()
        self._by_tag.clear()

    def _register(self, entry: SpriteEntry) -> None:
        if not entry.frames:
            return
        self._by_qualified[entry.qualified_id] = entry
        ns_list = self._by_namespace.setdefault(entry.namespace, [])
        ns_list[:] = [e for e in ns_list if e.sprite_id != entry.sprite_id]
        ns_list.append(entry)

        sid_list = self._by_sprite_id.setdefault(entry.sprite_id, [])
        sid_list[:] = [e for e in sid_list if e.qualified_id != entry.qualified_id]
        sid_list.append(entry)

        for m in entry.moods:
            m_list = self._by_mood.setdefault(m, [])
            m_list[:] = [e for e in m_list if e.qualified_id != entry.qualified_id]
            m_list.append(entry)

        for t in entry.tags:
            t_list = self._by_tag.setdefault(t, [])
            t_list[:] = [e for e in t_list if e.qualified_id != entry.qualified_id]
            t_list.append(entry)

    def _scan_directory(
        self,
        sprites_dir: Path,
        *,
        namespace: str,
        source: str,
        plugin_manifest: Any = None,
    ) -> None:
        if not sprites_dir.is_dir():
            return

        folder_manifest = _load_folder_manifest(sprites_dir)

        # Collect candidate sprite IDs in deterministic order:
        # 1. Declared in plugin.yaml (if plugin)
        # 2. Declared in sprites.yaml / sprites.json
        # 3. Discovered subdirectories or flat *.png files on disk
        ordered_ids: list[str] = []
        seen: set[str] = set()

        def _add_id(sid: str) -> None:
            clean = sid.strip()
            if clean and not clean.startswith("_") and clean not in seen:
                seen.add(clean)
                ordered_ids.append(clean)

        if plugin_manifest is not None and getattr(plugin_manifest, "sprites", None):
            for sid in plugin_manifest.sprites.keys():
                _add_id(str(sid))

        for sid in folder_manifest.keys():
            _add_id(str(sid))

        for child in sorted(sprites_dir.iterdir()):
            if child.name.startswith("_") or child.name.startswith("."):
                continue
            if child.is_dir():
                if any(f for f in child.glob("*.png") if not f.name.startswith("_")):
                    _add_id(child.name)
            elif child.is_file() and child.suffix.lower() == ".png":
                _add_id(child.stem)

        for sid in ordered_ids:
            meta = dict(folder_manifest.get(sid) or {})
            declared_frames: list[str] | None = None
            manifest_desc = ""
            if plugin_manifest is not None and sid in getattr(plugin_manifest, "sprites", {}):
                raw_sp = plugin_manifest.sprites[sid]
                if isinstance(raw_sp, dict):
                    manifest_desc = str(raw_sp.get("description", ""))
                    if isinstance(raw_sp.get("frames"), list):
                        declared_frames = [str(f) for f in raw_sp["frames"]]
                    if "moods" not in meta and raw_sp.get("moods"):
                        meta["moods"] = raw_sp["moods"]
                    if "tags" not in meta and raw_sp.get("tags"):
                        meta["tags"] = raw_sp["tags"]
                else:
                    manifest_desc = str(raw_sp)

            frames = _discover_frames_for_sprite(
                sprites_dir, sid, meta, declared_frames=declared_frames
            )
            if not frames:
                continue

            moods = _norm_tokens([sid, *list(_norm_tokens(meta.get("moods")))])
            tags = _norm_tokens([namespace, *list(_norm_tokens(meta.get("tags")))])
            desc = str(meta.get("description") or manifest_desc).strip()

            self._register(
                SpriteEntry(
                    namespace=namespace,
                    sprite_id=sid,
                    frames=frames,
                    moods=moods,
                    tags=tags,
                    description=desc,
                    source=source,
                )
            )

    def rebuild(
        self,
        *,
        plugins: dict[str, Any] | list[Any] | None = None,
        assets_sprites_dir: Path | None = None,
        local_sprites_dir: Path | None = None,
    ) -> int:
        """Re-scan `assets/sprites/`, loaded plugins, and git-ignored `./data/local_sprites/`."""
        self._clear()
        assets_dir = assets_sprites_dir if assets_sprites_dir is not None else self.assets_sprites_dir
        local_dir = local_sprites_dir if local_sprites_dir is not None else self.local_sprites_dir

        # 1. Shared core & asset sprite packs (`assets/sprites/core/` first, then other packs)
        if assets_dir is not None and assets_dir.is_dir():
            core_dir = assets_dir / "core"
            if core_dir.is_dir():
                self._scan_directory(core_dir, namespace="core", source="assets_core")
            for pack_dir in sorted(assets_dir.iterdir()):
                if not pack_dir.is_dir() or pack_dir.name == "core" or pack_dir.name.startswith((".", "_")):
                    continue
                self._scan_directory(pack_dir, namespace=pack_dir.name, source="assets_pack")

        # 2. Plugin-bundled sprites (`plugins/` + `./data/plugins/` + `./data/local_plugins/`)
        loaded_list = list(plugins.values()) if isinstance(plugins, dict) else list(plugins or [])
        for lp in loaded_list:
            pid = lp.manifest.id
            sprites_dir = lp.plugin_dir / "sprites"
            self._scan_directory(
                sprites_dir,
                namespace=pid,
                source="plugin",
                plugin_manifest=lp.manifest,
            )

        # 3. Git-ignored local evolved sprite packs (`./data/local_sprites/<pack>/`) — highest precedence
        if local_dir is not None and local_dir.is_dir():
            for pack_dir in sorted(local_dir.iterdir()):
                if not pack_dir.is_dir() or pack_dir.name.startswith((".", "_")):
                    continue
                self._scan_directory(pack_dir, namespace=pack_dir.name, source="local_evolved")

        logger.debug(
            "SpriteRegistry indexed %d sprites across %d namespace(s).",
            len(self._by_qualified),
            len(self._by_namespace),
        )
        return len(self._by_qualified)

    # ---- Lookup & Query API ----

    def __len__(self) -> int:
        return len(self._by_qualified)

    def get(self, namespace: str, sprite_id: str) -> SpriteEntry | None:
        return self._by_qualified.get(f"{namespace}:{sprite_id}")

    def get_qualified(self, qualified_id: str) -> SpriteEntry | None:
        ns, sid = parse_sprite_ref(qualified_id)
        if ns is None:
            return None
        return self.get(ns, sid)

    def find_by_mood(
        self, mood: str, *, preferred_namespace: str | None = None
    ) -> list[SpriteEntry]:
        key = str(mood or "").strip().lower()
        if not key:
            return []
        matches = list(self._by_mood.get(key) or [])
        if preferred_namespace:
            matches.sort(
                key=lambda e: (
                    0 if e.namespace == preferred_namespace else (1 if e.namespace == "core" else 2),
                    e.qualified_id,
                )
            )
        return matches

    def find_by_tags(
        self, tags: list[str] | tuple[str, ...], *, match_all: bool = False
    ) -> list[SpriteEntry]:
        wanted = _norm_tokens(tags)
        if not wanted:
            return []
        if match_all:
            sets = [{e.qualified_id for e in self._by_tag.get(t, [])} for t in wanted]
            common = set.intersection(*sets) if sets else set()
            return sorted(
                (self._by_qualified[q] for q in common), key=lambda e: e.qualified_id
            )
        seen: set[str] = set()
        out: list[SpriteEntry] = []
        for t in wanted:
            for e in self._by_tag.get(t, []):
                if e.qualified_id not in seen:
                    seen.add(e.qualified_id)
                    out.append(e)
        return out

    def list_sprites(
        self,
        *,
        plugin: str | None = None,
        mood: str | None = None,
        tag: str | None = None,
    ) -> list[SpriteEntry]:
        entries = list(self._by_qualified.values())
        if plugin:
            p_clean = plugin.strip()
            entries = [e for e in entries if e.namespace == p_clean]
        if mood:
            m_clean = mood.strip().lower()
            entries = [e for e in entries if m_clean in e.moods]
        if tag:
            t_clean = tag.strip().lower()
            entries = [e for e in entries if t_clean in e.tags]
        return sorted(entries, key=lambda e: (e.namespace, e.sprite_id))

    def score_sprite(self, entry: SpriteEntry, query_text: str, query_tokens: set[str] | None = None) -> int:
        """Compute lightweight lexical + topic relevance score for `entry` against `query_text`."""
        if not query_text:
            return 0
        low_q = query_text.lower().replace("-", " ").replace("_", " ")
        tokens = query_tokens if query_tokens is not None else _tokenize_query(query_text)
        if not tokens:
            return 0

        score = 0
        sid_phrase = entry.sprite_id.replace("_", " ").lower()
        if len(sid_phrase) >= 4 and sid_phrase in low_q:
            score += 18
        if entry.sprite_id.lower() in tokens:
            score += 14
        if entry.namespace.lower() in tokens:
            score += 9

        sid_parts = {p for p in entry.sprite_id.lower().split("_") if len(p) >= 3}
        ns_parts = {p for p in entry.namespace.lower().split("_") if len(p) >= 3}
        mood_set = set(entry.moods)
        tag_set = set(entry.tags)
        desc_words = {
            w for w in re.findall(r"[a-z0-9]+", (entry.description or "").lower()) if len(w) >= 3
        }

        score += 6 * len(tokens & sid_parts)
        score += 4 * len(tokens & ns_parts)
        score += 5 * len(tokens & mood_set)
        score += 5 * len(tokens & tag_set)
        score += 3 * len(tokens & desc_words)
        return score

    def rank_sprites(
        self,
        query_text: str = "",
        *,
        exclude_namespaces: set[str] | frozenset[str] = frozenset(),
        exclude_sprite_ids: set[str] | frozenset[str] = frozenset({"sleep"}),
        limit: int = 24,
        rotation_seed: int = 0,
    ) -> list[SpriteEntry]:
        """Return up to `limit` sprites: relevance-matched first, then rotated round-robin across all plugins.

        Prevents alphabetical starvation on large (100+) sprite pools while ensuring contextually
        relevant outfits (e.g. Tarantino, Barca, fika, transit) always float to the top.
        """
        cap = max(1, int(limit))
        pool = [
            e
            for e in self._by_qualified.values()
            if e.namespace not in exclude_namespaces and e.sprite_id not in exclude_sprite_ids
        ]
        if not pool:
            return []

        tokens = _tokenize_query(query_text)
        scored: list[tuple[int, SpriteEntry]] = []
        if tokens:
            for e in pool:
                sc = self.score_sprite(e, query_text, tokens)
                if sc > 0:
                    scored.append((sc, e))
            scored.sort(key=lambda pair: (-pair[0], pair[1].qualified_id))

        selected: list[SpriteEntry] = []
        seen_q: set[str] = set()
        # Keep up to ~75% of slots for top relevance matches (still leaving room for surprise variety)
        rel_cap = cap if cap <= 8 else max(8, int(cap * 0.75))
        for _, e in scored[:rel_cap]:
            selected.append(e)
            seen_q.add(e.qualified_id)

        if len(selected) >= cap:
            return selected[:cap]

        # Fill remaining slots using rotated round-robin across ALL namespaces (zero alphabetical bias!)
        by_ns: dict[str, list[SpriteEntry]] = {}
        for e in sorted(pool, key=lambda item: (item.namespace, item.sprite_id)):
            if e.qualified_id not in seen_q:
                by_ns.setdefault(e.namespace, []).append(e)

        ns_keys = sorted(by_ns.keys())
        if ns_keys:
            ns_shift = abs(int(rotation_seed)) % len(ns_keys)
            ns_keys = ns_keys[ns_shift:] + ns_keys[:ns_shift]
            idx = 0
            while len(selected) < cap:
                added_any = False
                for ns in ns_keys:
                    bucket = by_ns[ns]
                    if idx < len(bucket):
                        # Rotate within each namespace's sprites too so sprite #6/#7 appear regularly!
                        pos = (idx + abs(int(rotation_seed))) % len(bucket)
                        cand = bucket[pos]
                        if cand.qualified_id not in seen_q:
                            selected.append(cand)
                            seen_q.add(cand.qualified_id)
                            added_any = True
                            if len(selected) >= cap:
                                break
                if not added_any:
                    break
                idx += 1

        return selected[:cap]

    def resolve(
        self,
        plugin_id: str,
        emotion_or_ref: str,
        *,
        allow_cross_plugin: bool = True,
    ) -> SpriteEntry | None:
        """Resolve `(plugin_id, emotion_or_ref)` across the active plugin and shared sprite pool."""
        ref_ns, ref_id = parse_sprite_ref(emotion_or_ref)

        # 1. Explicit cross-plugin / core qualified ref (`tarantino_fan:pulp_fiction`, `core:idle_coffee`)
        if ref_ns is not None:
            exact_q = self.get(ref_ns, ref_id)
            if exact_q is not None:
                return exact_q

        # 2. Exact sprite match inside the active plugin
        exact_local = self.get(plugin_id, ref_id)
        if exact_local is not None:
            return exact_local

        # 3. Cross-plugin / shared-pool reuse (unqualified sprite_id, then mood metadata)
        if allow_cross_plugin and ref_id:
            core_match = self.get("core", ref_id)
            if core_match is not None:
                return core_match

            shared_id_matches = self._by_sprite_id.get(ref_id)
            if shared_id_matches:
                return shared_id_matches[0]

            mood_matches = self.find_by_mood(ref_id, preferred_namespace=plugin_id)
            if mood_matches:
                return mood_matches[0]

        # 4. Safe fallback to active plugin's first sprite, then core_hoodie / core, then any sprite
        for fallback_ns in (plugin_id, "core_hoodie", "core"):
            ns_entries = self._by_namespace.get(fallback_ns)
            if ns_entries:
                return ns_entries[0]

        return next(iter(self._by_qualified.values()), None)
