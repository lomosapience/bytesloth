"""Remote GitHub Plugin Registry client (`./data/config/registry_sources.json`).

Fetches live plugin catalogs (`registry.json`) from GitHub Raw URLs (with optional
`GITHUB_REGISTRY_TOKEN` Bearer auth for private repositories), compares SemVer
versions against installed plugins, verifies SHA-256 archive checksums, and
installs/updates plugins via `PluginManager` with instant hot-reload.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx
from pydantic import BaseModel, Field

from app.config import Settings
from app.core.persistence import atomic_write_json
from app.core.plugin_manager import LoadedPlugin, PluginManager

logger = logging.getLogger(__name__)

CORE_VERSION = "2.0.0"
DEFAULT_REGISTRY_NAME = "Official ByteSloth Plugins (GitHub)"
GITHUB_HOSTS = {"raw.githubusercontent.com", "github.com", "api.github.com"}


def parse_semver(version: str) -> tuple[int, int, int]:
    """Parse a SemVer string (e.g. '2.0.1' or 'v1.2') into a comparable 3-int tuple."""
    clean = (version or "0.0.0").strip().lstrip("vV")
    nums = [int(m) for m in re.findall(r"\d+", clean)[:3]]
    while len(nums) < 3:
        nums.append(0)
    return (nums[0], nums[1], nums[2])


def github_raw_to_contents_api(raw_url: str) -> str | None:
    """Convert raw.githubusercontent.com/<owner>/<repo>/<branch>/<path> to zero-lag GitHub Contents API URL."""
    parsed = urlparse((raw_url or "").strip())
    if (parsed.hostname or "").lower() != "raw.githubusercontent.com":
        return None
    parts = [p for p in parsed.path.split("/") if p]
    if len(parts) < 4:
        return None
    owner, repo, branch = parts[0], parts[1], parts[2]
    rel_path = "/".join(parts[3:])
    return f"https://api.github.com/repos/{owner}/{repo}/contents/{rel_path}?ref={branch}"


class RegistrySource(BaseModel):
    """Single remote plugin registry source persisted in `./data/config/registry_sources.json`."""

    id: str = "github_official"
    name: str = DEFAULT_REGISTRY_NAME
    url: str
    enabled: bool = True


class RemotePluginEntry(BaseModel):
    """Single plugin entry inside a remote `registry.json`."""

    id: str
    name: str
    version: str = "1.0.0"
    min_core_version: str = "2.0.0"
    description: str = ""
    priority: int = 50
    author: str = ""
    changelog: str = ""
    download_url: str
    sha256: str = ""
    size_bytes: int = 0
    preview_sprite_url: str = ""
    sprites: list[str] = Field(default_factory=list)
    source_id: str = "github_official"
    source_name: str = DEFAULT_REGISTRY_NAME


class PluginRegistryClient:
    """Manages remote GitHub plugin registry sources, update checks, and SHA-256 verified installs."""

    def __init__(
        self,
        settings: Settings,
        plugin_manager: PluginManager,
        *,
        sources_path: Path | None = None,
        http_transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.settings = settings
        self.plugin_manager = plugin_manager
        self.sources_path = sources_path or (
            settings.data_path / "config" / "registry_sources.json"
        )
        self.cache_path = settings.data_path / "config" / "registry_cache.json"
        self._http_transport = http_transport

        self._sources: list[RegistrySource] = []
        self._cached_entries: list[RemotePluginEntry] = []
        self._last_checked_at: str | None = None
        self._last_error: str | None = None
        self._repository: str = ""

        self._load_or_seed_sources()
        self._load_cache()

    def _load_cache(self) -> None:
        if not self.cache_path.exists():
            return
        try:
            raw = json.loads(self.cache_path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                return
            loaded: list[RemotePluginEntry] = []
            for item in raw.get("plugins") or []:
                if isinstance(item, dict):
                    try:
                        loaded.append(RemotePluginEntry.model_validate(item))
                    except Exception:
                        continue
            self._cached_entries = loaded
            self._last_checked_at = raw.get("last_checked_at")
            self._repository = str(raw.get("repository") or "")
        except Exception as exc:
            logger.debug("Failed to load registry cache %s: %s", self.cache_path, exc)

    def _save_cache(self) -> None:
        try:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_json(
                self.cache_path,
                {
                    "version": 1,
                    "last_checked_at": self._last_checked_at,
                    "repository": self._repository,
                    "plugins": [e.model_dump() for e in self._cached_entries],
                },
            )
        except Exception as exc:
            logger.debug("Failed to save registry cache %s: %s", self.cache_path, exc)

    # ---- Source Persistence (`./data/config/registry_sources.json`) ----

    def _load_or_seed_sources(self) -> None:
        self.sources_path.parent.mkdir(parents=True, exist_ok=True)
        if self.sources_path.exists():
            try:
                raw = json.loads(self.sources_path.read_text(encoding="utf-8"))
                items = raw.get("sources", raw) if isinstance(raw, dict) else raw
                loaded: list[RegistrySource] = []
                if isinstance(items, list):
                    for item in items:
                        try:
                            loaded.append(RegistrySource.model_validate(item))
                        except Exception:
                            continue
                if loaded:
                    self._sources = loaded
                    return
            except Exception as exc:
                logger.warning("Failed to parse %s, re-seeding default registry: %s", self.sources_path, exc)

        default_url = self.settings.plugin_registry_url.strip()
        self._sources = (
            [
                RegistrySource(
                    id="github_official",
                    name=DEFAULT_REGISTRY_NAME,
                    url=default_url,
                    enabled=True,
                )
            ]
            if default_url
            else []
        )
        self._save_sources()

    def _save_sources(self) -> None:
        payload = {
            "version": 1,
            "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "sources": [s.model_dump() for s in self._sources],
        }
        atomic_write_json(self.sources_path, payload)

    def list_sources(self) -> list[RegistrySource]:
        return list(self._sources)

    def _build_auth_headers(self, url: str) -> dict[str, str]:
        headers: dict[str, str] = {
            "Accept": "application/json, application/octet-stream;q=0.9",
            "User-Agent": f"ByteSloth/{CORE_VERSION}",
        }
        token = self.settings.github_registry_token.strip()
        if token:
            host = (urlparse(url).hostname or "").lower()
            if host in GITHUB_HOSTS or host.endswith(".githubusercontent.com"):
                headers["Authorization"] = f"Bearer {token}"
        return headers

    def _make_async_client(self, timeout_sec: float) -> httpx.AsyncClient:
        if self._http_transport is not None:
            return httpx.AsyncClient(
                timeout=timeout_sec, follow_redirects=True, transport=self._http_transport
            )
        return httpx.AsyncClient(timeout=timeout_sec, follow_redirects=True)

    # ---- Fetching & Update Detection ----

    async def check_for_updates(self) -> dict[str, Any]:
        """Fetch live `registry.json` from all enabled sources and compute update availability."""
        enabled_sources = [s for s in self._sources if s.enabled and s.url.strip()]
        fetched: list[RemotePluginEntry] = []
        errors: list[str] = []
        repo_name = ""

        async with self._make_async_client(12.0) as client:
            for src in enabled_sources:
                try:
                    resp: httpx.Response | None = None
                    api_url = github_raw_to_contents_api(src.url)
                    if api_url is not None:
                        try:
                            api_headers = {
                                **self._build_auth_headers(api_url),
                                "Accept": "application/vnd.github.raw+json",
                            }
                            api_resp = await client.get(api_url, headers=api_headers)
                            if api_resp.status_code == 200:
                                resp = api_resp
                        except Exception as api_exc:
                            logger.debug(
                                "GitHub Contents API check fell back to raw URL (%s): %s",
                                src.url,
                                api_exc,
                            )
                    if resp is None:
                        resp = await client.get(src.url, headers=self._build_auth_headers(src.url))
                        resp.raise_for_status()
                    data = resp.json()
                    if isinstance(data, dict) and data.get("repository") and not repo_name:
                        repo_name = str(data["repository"])
                    raw_plugins = data.get("plugins", []) if isinstance(data, dict) else data
                    if not isinstance(raw_plugins, list):
                        raise ValueError("registry.json must contain a 'plugins' list")
                    for item in raw_plugins:
                        if not isinstance(item, dict):
                            continue
                        entry = RemotePluginEntry.model_validate(
                            {
                                **item,
                                "source_id": src.id,
                                "source_name": src.name,
                            }
                        )
                        fetched.append(entry)
                except Exception as exc:
                    msg = f"{src.name}: {type(exc).__name__}: {exc}"
                    logger.warning("Remote registry fetch failed (%s): %s", src.url, msg)
                    errors.append(msg)

        self._last_checked_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        if fetched or not errors:
            self._cached_entries = fetched
            self._repository = repo_name
            self._last_error = "; ".join(errors) if errors else None
            self._save_cache()
        else:
            self._last_error = "; ".join(errors)

        return self.get_registry_payload()

    def _serialize_entry(self, entry: RemotePluginEntry) -> dict[str, Any]:
        installed_lp: LoadedPlugin | None = None
        try:
            installed_lp = self.plugin_manager.get_plugin(entry.id)
        except KeyError:
            installed_lp = None

        installed_version = installed_lp.manifest.version if installed_lp else None
        remote_v = parse_semver(entry.version)
        inst_v = parse_semver(installed_version) if installed_version else None
        min_core_v = parse_semver(entry.min_core_version)
        compatible = parse_semver(CORE_VERSION) >= min_core_v
        local_override = self.plugin_manager.has_local_override(entry.id)
        update_available = bool(
            installed_lp is not None
            and inst_v is not None
            and remote_v > inst_v
            and not local_override
        )

        if local_override:
            status = "local_override"
        elif installed_lp is None:
            status = "available"
        elif update_available:
            status = "update_available"
        else:
            status = "installed"

        return {
            **entry.model_dump(),
            "installed": installed_lp is not None,
            "installed_version": installed_version,
            "update_available": update_available,
            "local_override": local_override,
            "compatible": compatible,
            "status": status,
        }

    def get_registry_payload(self) -> dict[str, Any]:
        serialized = [self._serialize_entry(e) for e in self._cached_entries]
        updates_count = sum(1 for item in serialized if item["update_available"])
        local_overrides_count = sum(1 for item in serialized if item.get("local_override"))
        return {
            "core_version": CORE_VERSION,
            "repository": self._repository,
            "sources": [s.model_dump() for s in self._sources],
            "token_configured": bool(self.settings.github_registry_token.strip()),
            "last_checked_at": self._last_checked_at,
            "last_error": self._last_error,
            "updates_available": updates_count,
            "local_overrides_count": local_overrides_count,
            "plugins": serialized,
        }

    # ---- Download, SHA-256 Verification & Hot-Reload Install ----

    async def install_plugin(self, plugin_id: str) -> tuple[LoadedPlugin, RemotePluginEntry]:
        """Download a plugin archive from the remote GitHub registry, verify SHA-256, and install."""
        entry = next((e for e in self._cached_entries if e.id == plugin_id), None)
        if entry is None:
            await self.check_for_updates()
            entry = next((e for e in self._cached_entries if e.id == plugin_id), None)
        if entry is None:
            raise KeyError(f"Plugin '{plugin_id}' was not found in remote registry.")

        if parse_semver(CORE_VERSION) < parse_semver(entry.min_core_version):
            raise ValueError(
                f"Plugin '{plugin_id}' requires ByteSloth core >= {entry.min_core_version} "
                f"(current: {CORE_VERSION})."
            )

        async with self._make_async_client(25.0) as client:
            resp = await client.get(
                entry.download_url,
                headers=self._build_auth_headers(entry.download_url),
            )
            resp.raise_for_status()
            zip_bytes = resp.content

        if entry.sha256.strip():
            actual_sha = hashlib.sha256(zip_bytes).hexdigest()
            if actual_sha.lower() != entry.sha256.strip().lower():
                raise ValueError(
                    f"SHA-256 mismatch for '{plugin_id}': expected {entry.sha256[:12]}..., "
                    f"got {actual_sha[:12]}..."
                )

        lp = self.plugin_manager.install_from_zip_bytes(zip_bytes)
        logger.info(
            "Installed/updated plugin '%s' v%s from remote registry (%s)",
            lp.manifest.id,
            lp.manifest.version,
            entry.source_name,
        )
        return lp, entry

    async def update_all_plugins(self) -> dict[str, Any]:
        """Sequentially download, verify SHA-256, and hot-reload all compatible plugins with updates."""
        if not self._cached_entries:
            await self.check_for_updates()

        serialized = [self._serialize_entry(e) for e in self._cached_entries]
        skipped_local = [str(item["id"]) for item in serialized if item.get("local_override")]
        candidates = [
            item
            for item in serialized
            if item["update_available"] and item["compatible"] and not item.get("local_override")
        ]

        updated: list[dict[str, str]] = []
        failed: list[dict[str, str]] = []

        for item in candidates:
            pid = str(item["id"])
            from_ver = str(item.get("installed_version") or "")
            try:
                lp, _ = await self.install_plugin(pid)
                updated.append(
                    {
                        "id": lp.manifest.id,
                        "name": lp.manifest.name,
                        "from_version": from_ver,
                        "to_version": lp.manifest.version,
                    }
                )
            except Exception as exc:
                logger.warning("Bulk update failed for plugin '%s': %s", pid, exc)
                failed.append({"id": pid, "error": f"{type(exc).__name__}: {exc}"})

        return {
            "updated": updated,
            "failed": failed,
            "skipped_local": skipped_local,
            "updated_count": len(updated),
            "failed_count": len(failed),
            "registry": self.get_registry_payload(),
        }
