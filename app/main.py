"""FastAPI entrypoint for ByteSloth — Live Dashboard, Simulator & Plugin Hub."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from app.config import Settings, get_settings
from app.core.evolution import EvolutionUnavailableError
from app.core.llm_router.config import estimate_model_intelligence
from app.core.service import ByteSlothService
from app.models import (
    AddMemoryRequest,
    AnimationConfigRequest,
    CustomMessageRequest,
    DirectChatRequest,
    EvolutionWishCreateRequest,
    ModelFetchRequest,
    ModelMoveRequest,
    ModelProviderCreateRequest,
    ModelProviderUpdateRequest,
    ModelReorderRequest,
    PluginActionRequest,
    PluginDateEventRequest,
    PluginUpdateRequest,
    PreviewRequest,
    ProposalStatusRequest,
    RotationConfigRequest,
    RouterFetchModelsRequest,
    RouterModelUpsertRequest,
    RouterPoolReorderRequest,
    RouterPoolUpsertRequest,
    RouterProbeDiscoveredRequest,
    RouterProviderUpsertRequest,
    RouterYamlUpdateRequest,
    SimulateIsolationRequest,
    SimulateReconnectionRequest,
)

WEB_DIR = Path(__file__).resolve().parent / "web"
LOG_FORMAT = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
MAX_APP_LOG_BYTES = 2 * 1024 * 1024
APP_LOG_BACKUPS = 2


def _configure_logging(cfg: Settings) -> Path | None:
    """Configure console + persistent rotating file logging (`./data/logs/bytesloth.log`)."""
    level = getattr(logging, cfg.log_level.upper(), logging.INFO)
    logging.basicConfig(level=level, format=LOG_FORMAT)
    root = logging.getLogger()
    root.setLevel(level)

    for existing in list(root.handlers):
        if getattr(existing, "_bytesloth_rotating_log", False):
            root.removeHandler(existing)
            try:
                existing.close()
            except Exception:
                pass

    log_path = cfg.data_path / "logs" / "bytesloth.log"
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(
            log_path,
            maxBytes=MAX_APP_LOG_BYTES,
            backupCount=APP_LOG_BACKUPS,
            encoding="utf-8",
        )
        handler.setLevel(level)
        handler.setFormatter(logging.Formatter(LOG_FORMAT))
        setattr(handler, "_bytesloth_rotating_log", True)
        root.addHandler(handler)
        return log_path
    except Exception as exc:
        logging.getLogger(__name__).warning("Persistent file logging disabled (%s): %s", log_path, exc)
        return None


class NoCacheStaticFiles(StaticFiles):
    """Serve static Web UI files with `Cache-Control: no-cache` so browsers always revalidate."""

    async def get_response(self, path: str, scope) -> Response:
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-cache"
        return response


def create_app(
    settings: Settings | None = None,
    *,
    service: ByteSlothService | None = None,
    run_scheduler: bool = True,
) -> FastAPI:
    cfg = settings or get_settings()
    _configure_logging(cfg)

    sloth_service = service or ByteSlothService(cfg)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.service = sloth_service
        await sloth_service.start(run_scheduler=run_scheduler)
        try:
            yield
        finally:
            await sloth_service.stop()

    app = FastAPI(
        title="ByteSloth",
        description="ByteSloth v2.0 — Autonomous Soul & Priority Model Failover E-Ink Companion.",
        version="2.0.0",
        lifespan=lifespan,
    )
    app.state.service = sloth_service

    if WEB_DIR.exists():
        app.mount("/static", NoCacheStaticFiles(directory=WEB_DIR), name="static")

    @app.get("/", include_in_schema=False)
    async def index() -> Response:
        index_path = WEB_DIR / "index.html"
        html = index_path.read_text(encoding="utf-8")
        mtimes = [
            int(p.stat().st_mtime)
            for p in (WEB_DIR / "app.js", WEB_DIR / "style.css")
            if p.exists()
        ]
        ver = str(max(mtimes)) if mtimes else "1"
        html = html.replace('"/static/style.css"', f'"/static/style.css?v={ver}"')
        html = html.replace('"/static/app.js"', f'"/static/app.js?v={ver}"')
        return HTMLResponse(content=html, headers={"Cache-Control": "no-cache"})

    @app.get("/health")
    async def health() -> dict[str, Any]:
        status = app.state.service.display.get_status()
        return {
            "status": "ok",
            "version": "2.0.0",
            "backend": status.backend,
            "total_updates": status.total_updates,
            "plugins_loaded": len(app.state.service.plugin_manager.list_plugins()),
            "active_brain": app.state.service.model_router.get_active_brain_info(),
        }

    # ---- Live Frame, State & Simulator ----

    @app.get("/api/frame.png")
    async def get_frame_png() -> Response:
        png = app.state.service.get_latest_png()
        if png is None:
            raise HTTPException(status_code=503, detail="Frame not rendered yet.")
        return Response(
            content=png,
            media_type="image/png",
            headers={"Cache-Control": "no-store, max-age=0"},
        )

    @app.get("/api/screen/stream")
    async def stream_screen() -> StreamingResponse:
        """Live MJPEG stream of crisp 1-bit 250x122 PNG frames driven by the Animation Ticker."""

        async def mjpeg_generator():
            async for png_bytes in app.state.service.stream_frames():
                header = (
                    b"--frame\r\n"
                    b"Content-Type: image/png\r\n"
                    + f"Content-Length: {len(png_bytes)}\r\n\r\n".encode("ascii")
                )
                yield header + png_bytes + b"\r\n"

        return StreamingResponse(
            mjpeg_generator(),
            media_type="multipart/x-mixed-replace; boundary=frame",
            headers={
                "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
                "Pragma": "no-cache",
            },
        )

    @app.get("/api/state")
    async def get_state() -> dict[str, Any]:
        return app.state.service.get_state_payload()

    @app.get("/api/history")
    async def get_history(limit: int = Query(default=20, ge=1, le=100)) -> dict[str, Any]:
        entries = app.state.service.history.get_recent_entries(limit=limit)
        return {"items": [e.model_dump(by_alias=True) for e in entries]}

    @app.get("/api/behavior-log")
    async def get_behavior_log_jsonl() -> Response:
        """Serve the raw AI-native JSON Lines behavior log (`./data/behavior_log.jsonl`)."""
        log_path = app.state.service.history.log_path
        content = log_path.read_text(encoding="utf-8") if log_path.exists() else ""
        return Response(
            content=content,
            media_type="application/x-ndjson",
            headers={"Cache-Control": "no-store"},
        )

    @app.post("/api/refresh")
    async def force_refresh(force_full: bool = False) -> dict[str, Any]:
        return await app.state.service.refresh(source="manual_refresh", force_full=force_full)

    @app.post("/api/preview")
    async def preview_sprite(req: PreviewRequest) -> dict[str, Any]:
        try:
            return await app.state.service.preview_sprite(
                plugin_id=req.plugin_id,
                emotion=req.emotion,
                caption=req.caption,
                is_sleep=req.is_sleep,
            )
        except (KeyError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/say")
    async def custom_message(req: CustomMessageRequest) -> dict[str, Any]:
        return await app.state.service.say_custom(
            caption=req.caption,
            plugin_id=req.plugin_id,
            emotion=req.emotion,
        )

    @app.post("/api/chat")
    async def direct_chat_send(req: DirectChatRequest) -> dict[str, Any]:
        try:
            return await app.state.service.handle_direct_chat(
                message=req.message,
                source=req.source,
                sender_id=req.sender_id,
            )
        except KeyError as exc:
            raise HTTPException(
                status_code=404,
                detail="Direct Chat plugin is not installed. Install `direct_chat` from Plugin Hub.",
            ) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/chat/history")
    async def direct_chat_history(limit: int = 20) -> dict[str, Any]:
        try:
            return app.state.service.get_direct_chat_history(limit=max(1, min(100, limit)))
        except KeyError as exc:
            raise HTTPException(
                status_code=404,
                detail="Direct Chat plugin is not installed. Install `direct_chat` from Plugin Hub.",
            ) from exc

    @app.post("/api/simulate/{scenario_id}")
    async def simulate_scenario(scenario_id: str) -> dict[str, Any]:
        try:
            return await app.state.service.run_scenario(scenario_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/api/animation")
    async def get_animation() -> dict[str, Any]:
        return app.state.service.get_animation_status()

    @app.post("/api/animation")
    async def configure_animation(req: AnimationConfigRequest) -> dict[str, Any]:
        return await app.state.service.configure_animation(
            enabled=req.enabled,
            interval_seconds=req.interval_seconds,
            cadence_mode=req.cadence_mode,
        )

    @app.get("/api/rotation")
    async def get_rotation() -> dict[str, Any]:
        return app.state.service.plugin_manager.get_rotation_status()

    @app.post("/api/rotation")
    async def configure_rotation(req: RotationConfigRequest) -> dict[str, Any]:
        return await app.state.service.configure_rotation(
            spotlight_every_n_cycles=req.spotlight_every_n_cycles,
        )

    # ---- Plugin Manager & Local Hub Registry ----

    @app.get("/api/sprites")
    async def list_shared_sprites(
        plugin: str | None = None,
        mood: str | None = None,
        tag: str | None = None,
    ) -> dict[str, Any]:
        svc: ByteSlothService = app.state.service
        entries = svc.plugin_manager.sprite_registry.list_sprites(
            plugin=plugin, mood=mood, tag=tag
        )
        return {
            "count": len(entries),
            "sprites": [e.to_dict() for e in entries],
        }

    @app.get("/api/plugins")
    async def list_plugins() -> dict[str, Any]:
        svc: ByteSlothService = app.state.service
        active_pid = svc._current_frame.plugin_id if svc._current_frame else None
        return {
            "plugins": [
                svc.plugin_manager.serialize_plugin(lp, active_plugin_id=active_pid)
                for lp in svc.plugin_manager.list_plugins()
            ]
        }

    @app.get("/api/plugins/{plugin_id}/preview.png")
    async def get_plugin_preview_sprite(plugin_id: str) -> FileResponse:
        svc: ByteSlothService = app.state.service
        try:
            lp = svc.plugin_manager.get_plugin(plugin_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

        preferred = [k for k in ("idle", "neutral", "happy") if k in lp.manifest.sprites]
        remaining = sorted(k for k in lp.manifest.sprites if k not in {"idle", "neutral", "happy"})
        for key in [*preferred, *remaining]:
            frames = lp.plugin.sprite_frames(key)
            if frames and frames[0].is_file():
                return FileResponse(
                    frames[0],
                    media_type="image/png",
                    headers={"Cache-Control": "public, max-age=300"},
                )
        raise HTTPException(
            status_code=404,
            detail=f"No preview sprite found for plugin '{plugin_id}'",
        )

    @app.patch("/api/plugins/{plugin_id}")
    async def update_plugin(plugin_id: str, req: PluginUpdateRequest) -> dict[str, Any]:
        svc: ByteSlothService = app.state.service
        try:
            lp = svc.plugin_manager.update_plugin(
                plugin_id, enabled=req.enabled, new_settings=req.settings
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        await svc.notify_plugin_updated(plugin_id)
        active_pid = svc._current_frame.plugin_id if svc._current_frame else None
        return {"plugin": svc.plugin_manager.serialize_plugin(lp, active_plugin_id=active_pid)}

    @app.post("/api/plugins/{plugin_id}/test")
    async def test_plugin(plugin_id: str) -> dict[str, Any]:
        try:
            return await app.state.service.test_plugin_now(plugin_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/plugins/{plugin_id}/events")
    async def add_plugin_date_event(
        plugin_id: str, req: PluginDateEventRequest
    ) -> dict[str, Any]:
        try:
            return await app.state.service.add_plugin_date_event(
                plugin_id=plugin_id,
                setting_key=req.setting_key,
                date_str=req.date,
                time_str=req.time,
                description=req.description,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.delete("/api/plugins/{plugin_id}/events/{event_id}")
    async def delete_plugin_date_event(
        plugin_id: str, event_id: str, setting_key: str = Query(default="events")
    ) -> dict[str, Any]:
        try:
            return await app.state.service.delete_plugin_date_event(
                plugin_id=plugin_id,
                setting_key=setting_key,
                event_id=event_id,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/plugins/reload")
    async def reload_plugins() -> dict[str, Any]:
        ids = await app.state.service.hot_reload_plugins()
        return {"reloaded": ids}

    @app.get("/api/hub")
    async def list_hub() -> dict[str, Any]:
        return {"packages": app.state.service.plugin_manager.list_hub_catalog()}

    @app.post("/api/hub/install/{plugin_id}")
    async def install_hub_plugin(plugin_id: str) -> dict[str, Any]:
        svc: ByteSlothService = app.state.service
        prev_plugins = svc.plugin_manager.list_plugins()
        try:
            lp = svc.plugin_manager.install_from_hub(plugin_id)
            await svc.hot_reload_plugins(previous_plugins=prev_plugins)
            lp = svc.plugin_manager.get_plugin(lp.manifest.id)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        active_pid = svc._current_frame.plugin_id if svc._current_frame else None
        return {
            "installed": lp.manifest.id,
            "hot_reloaded": True,
            "plugin": svc.plugin_manager.serialize_plugin(lp, active_plugin_id=active_pid),
        }

    @app.post("/api/hub/upload")
    async def upload_plugin_zip(file: UploadFile = File(...)) -> dict[str, Any]:
        svc: ByteSlothService = app.state.service
        if not (file.filename or "").lower().endswith(".zip"):
            raise HTTPException(status_code=400, detail="Please upload a .zip plugin archive.")
        data = await file.read()
        if len(data) > 10 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="Plugin archive exceeds 10 MB limit.")
        if svc.plugin_manager.zip_has_plugin_manifest(data):
            prev_plugins = svc.plugin_manager.list_plugins()
            try:
                lp = svc.plugin_manager.install_from_zip_bytes(data)
                await svc.hot_reload_plugins(previous_plugins=prev_plugins)
                lp = svc.plugin_manager.get_plugin(lp.manifest.id)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            active_pid = svc._current_frame.plugin_id if svc._current_frame else None
            return {
                "installed": lp.manifest.id,
                "kind": "plugin",
                "hot_reloaded": True,
                "plugin": svc.plugin_manager.serialize_plugin(lp, active_plugin_id=active_pid),
            }

        try:
            res = svc.plugin_manager.install_vital_mappings_from_zip_bytes(data)
            registered = svc.soul.register_local_evolution_stats()
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {
            "installed": "vital_mappings",
            "kind": "vital_mappings",
            "registered_stats": sorted(registered.keys()),
            "plugins": res["plugins"],
        }

    # ---- Remote GitHub Plugin Registry (`./data/config/registry_sources.json`) ----

    @app.get("/api/registry")
    async def get_remote_registry() -> dict[str, Any]:
        return app.state.service.registry.get_registry_payload()

    @app.post("/api/registry/check")
    async def check_remote_registry() -> dict[str, Any]:
        return await app.state.service.registry.check_for_updates()

    @app.post("/api/registry/install/{plugin_id}")
    async def install_remote_registry_plugin(plugin_id: str) -> dict[str, Any]:
        svc: ByteSlothService = app.state.service
        prev_plugins = svc.plugin_manager.list_plugins()
        try:
            lp, entry = await svc.registry.install_plugin(plugin_id)
            await svc.hot_reload_plugins(previous_plugins=prev_plugins)
            lp = svc.plugin_manager.get_plugin(lp.manifest.id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(
                status_code=502,
                detail=f"Failed to download plugin '{plugin_id}': {type(exc).__name__}: {exc}",
            ) from exc
        active_pid = svc._current_frame.plugin_id if svc._current_frame else None
        return {
            "installed": lp.manifest.id,
            "version": lp.manifest.version,
            "hot_reloaded": True,
            "plugin": svc.plugin_manager.serialize_plugin(lp, active_plugin_id=active_pid),
            "registry_entry": entry.model_dump(),
            "registry": svc.registry.get_registry_payload(),
        }

    @app.post("/api/registry/update-all")
    async def update_all_remote_registry_plugins() -> dict[str, Any]:
        svc: ByteSlothService = app.state.service
        prev_plugins = svc.plugin_manager.list_plugins()
        result = await svc.registry.update_all_plugins()
        updated = int(result.get("updated_count", 0)) > 0
        if updated:
            await svc.hot_reload_plugins(previous_plugins=prev_plugins)
        result["hot_reloaded"] = updated
        return result

    # ---- Character Progression & Daily Evolution Proposals (`agy` CLI) ----

    @app.get("/api/evolution")
    async def get_evolution() -> dict[str, Any]:
        return app.state.service.get_evolution_payload()

    @app.get("/api/evolution/snapshot-sheet.png")
    async def get_evolution_snapshot_sheet() -> Response:
        svc: ByteSlothService = app.state.service
        from datetime import datetime as _dt

        day_key = _dt.now(svc.plugin_manager._tz).date().isoformat()
        sheet_png, _ = svc.evolution.sampler.build_contact_sheet_png(day_key)
        if sheet_png is None:
            raise HTTPException(status_code=404, detail="No daily screen snapshots captured yet.")
        return Response(
            content=sheet_png,
            media_type="image/png",
            headers={"Cache-Control": "no-store"},
        )

    @app.post("/api/evolution/propose")
    async def trigger_evolution_proposal() -> dict[str, Any]:
        try:
            proposal = await app.state.service.generate_evolution_proposal()
        except EvolutionUnavailableError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        return {"proposal": proposal}

    @app.patch("/api/evolution/proposals/{proposal_id}")
    async def update_evolution_proposal(
        proposal_id: str, req: ProposalStatusRequest
    ) -> dict[str, Any]:
        try:
            updated = app.state.service.update_evolution_proposal_status(
                proposal_id, req.status, reason=req.reason
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {"proposal": updated}

    @app.post("/api/evolution/proposals/{proposal_id}/apply-patch")
    async def apply_evolution_proposal_patch(proposal_id: str) -> dict[str, Any]:
        try:
            updated = app.state.service.apply_evolution_patch(proposal_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {
            "ok": True,
            "proposal": updated,
            "skipped_tweaks": list(getattr(app.state.service, "_last_apply_skipped_tweaks", [])),
        }

    @app.post("/api/evolution/proposals/{proposal_id}/rollback")
    async def rollback_evolution_proposal_patch(proposal_id: str) -> dict[str, Any]:
        try:
            updated = app.state.service.rollback_evolution_patch(proposal_id)
        except (KeyError, FileNotFoundError) as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"ok": True, "proposal": updated}

    @app.get("/api/evolution/wishes")
    async def list_evolution_wishes() -> dict[str, Any]:
        return {
            "wishes": [w.model_dump() for w in app.state.service.evolution.list_wishes()]
        }

    @app.post("/api/evolution/wishes")
    async def create_evolution_wish(req: EvolutionWishCreateRequest) -> dict[str, Any]:
        try:
            wish = app.state.service.evolution.add_wish(req.text)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"ok": True, "wish": wish.model_dump()}

    @app.delete("/api/evolution/wishes/{wish_id}")
    async def delete_evolution_wish(wish_id: str) -> dict[str, Any]:
        removed = app.state.service.evolution.delete_wish(wish_id)
        if not removed:
            raise HTTPException(status_code=404, detail=f"Unknown wish: {wish_id!r}")
        return {"ok": True, "deleted": wish_id}

    @app.get("/api/evolution/rules")
    async def list_evolved_dialogue_rules() -> dict[str, Any]:
        return {
            "rules": [r.model_dump() for r in app.state.service.soul.list_evolved_rules()]
        }

    @app.delete("/api/evolution/rules/{rule_id}")
    async def delete_evolved_dialogue_rule(rule_id: str) -> dict[str, Any]:
        removed = app.state.service.soul.remove_evolved_rule(rule_id)
        if not removed:
            raise HTTPException(status_code=404, detail=f"Unknown evolved rule: {rule_id!r}")
        return {"ok": True, "deleted": rule_id}

    # ---- v2.0 Priority Model Chain Manager (`./data/models_chain.json`) ----

    @app.get("/api/models")
    async def list_models() -> dict[str, Any]:
        return app.state.service.model_router.get_chain_payload()

    @app.get("/api/llm-router")
    async def get_llm_router_status() -> dict[str, Any]:
        status = app.state.service.model_router.get_pool_router_status()
        if status is None:
            return {"enabled": False, "pools": {}, "models": {}}
        return {"enabled": True, **status}

    @app.post("/api/llm-router/reload")
    async def reload_llm_router() -> dict[str, Any]:
        router = app.state.service.model_router
        try:
            status = router.reload_pool_router()
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid LLM router config: {exc}") from exc
        return {
            "ok": True,
            "pool_router": status,
            "chain": router.get_chain_payload(),
        }

    @app.post("/api/llm-router/reset")
    async def reset_llm_router_override() -> dict[str, Any]:
        router = app.state.service.model_router
        try:
            status = router.reset_pool_router_override()
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {
            "ok": True,
            "pool_router": status,
            "chain": router.get_chain_payload(),
        }

    @app.get("/api/llm-router/yaml")
    async def get_llm_router_yaml() -> dict[str, Any]:
        router = app.state.service.model_router
        path_str, yaml_text = router.get_router_yaml_text()
        return {"ok": True, "path": path_str, "yaml_text": yaml_text}

    @app.put("/api/llm-router/yaml")
    async def save_llm_router_yaml(req: RouterYamlUpdateRequest) -> dict[str, Any]:
        router = app.state.service.model_router
        try:
            status = router.save_router_yaml_text(req.yaml_text)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid router YAML: {exc}") from exc
        return {
            "ok": True,
            "pool_router": status,
            "chain": router.get_chain_payload(),
        }

    @app.post("/api/llm-router/providers/fetch-models")
    async def fetch_llm_router_provider_models(req: RouterFetchModelsRequest) -> dict[str, Any]:
        router = app.state.service.model_router
        try:
            models = await router.fetch_router_provider_models(req)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(
                status_code=502,
                detail=f"Could not fetch models from provider: {type(exc).__name__}: {exc}",
            ) from exc
        intel_map = {
            name: {"score": s, "label": lbl}
            for name in models
            for s, lbl in [estimate_model_intelligence(name)]
        }
        return {"ok": True, "models": models, "intelligence_map": intel_map}

    @app.put("/api/llm-router/providers/{provider_id}")
    async def upsert_llm_router_provider(
        provider_id: str, req: RouterProviderUpsertRequest
    ) -> dict[str, Any]:
        router = app.state.service.model_router
        try:
            status = router.upsert_router_provider(provider_id, req)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {
            "ok": True,
            "provider_id": provider_id,
            "pool_router": status,
            "chain": router.get_chain_payload(),
        }

    @app.delete("/api/llm-router/providers/{provider_id}")
    async def delete_llm_router_provider(provider_id: str) -> dict[str, Any]:
        router = app.state.service.model_router
        try:
            status = router.delete_router_provider(provider_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {
            "ok": True,
            "deleted": provider_id,
            "pool_router": status,
            "chain": router.get_chain_payload(),
        }

    @app.post("/api/llm-router/providers/{provider_id}/ping")
    async def ping_llm_router_provider(provider_id: str) -> dict[str, Any]:
        router = app.state.service.model_router
        try:
            res = await router.ping_router_provider(provider_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {**res, "pool_router": router.get_pool_router_status()}

    @app.put("/api/llm-router/models/{model_id}")
    async def upsert_llm_router_model(
        model_id: str, req: RouterModelUpsertRequest
    ) -> dict[str, Any]:
        router = app.state.service.model_router
        try:
            status = router.upsert_router_model(model_id, req)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        verification: dict[str, Any] | None = None
        if req.verify:
            try:
                verification = await router.verify_router_model(model_id, force=False)
                status = router.get_pool_router_status() or status
            except Exception as exc:
                verification = {"model_id": model_id, "ok": False, "error": str(exc)[:220]}
        out: dict[str, Any] = {
            "ok": True,
            "model_id": model_id,
            "pool_router": status,
            "chain": router.get_chain_payload(),
        }
        if verification is not None:
            out["verification"] = verification
        return out

    @app.post("/api/llm-router/models/{model_id}/verify")
    async def verify_llm_router_model(model_id: str, force: bool = True) -> dict[str, Any]:
        router = app.state.service.model_router
        try:
            res = await router.verify_router_model(model_id, force=force)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {
            "ok": bool(res.get("ok")),
            "result": res,
            "pool_router": router.get_pool_router_status(),
        }

    @app.post("/api/llm-router/providers/{provider_id}/verify-models")
    async def verify_llm_router_provider_models(
        provider_id: str, force: bool = False
    ) -> dict[str, Any]:
        router = app.state.service.model_router
        try:
            summary = await router.verify_router_provider_models(
                provider_id=provider_id, force=force
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {
            "ok": True,
            "summary": summary,
            "pool_router": router.get_pool_router_status(),
        }

    @app.post("/api/llm-router/providers/{provider_id}/probe-discovered")
    async def probe_llm_router_discovered_models(
        provider_id: str, req: RouterProbeDiscoveredRequest
    ) -> dict[str, Any]:
        router = app.state.service.model_router
        try:
            results = await router.probe_discovered_provider_models(
                provider_id, req.models, force=req.force
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        pool_status = router.get_pool_router_status() or {}
        return {
            "ok": True,
            "results": results,
            "discovered_probes": pool_status.get("discovered_probes", {}),
            "pool_router": pool_status,
        }

    @app.delete("/api/llm-router/models/{model_id}")
    async def delete_llm_router_model(model_id: str) -> dict[str, Any]:
        router = app.state.service.model_router
        try:
            status = router.delete_router_model(model_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {
            "ok": True,
            "deleted": model_id,
            "pool_router": status,
            "chain": router.get_chain_payload(),
        }

    @app.put("/api/llm-router/pools/{pool_name}")
    async def upsert_llm_router_pool(
        pool_name: str, req: RouterPoolUpsertRequest
    ) -> dict[str, Any]:
        router = app.state.service.model_router
        try:
            status = router.upsert_router_pool(pool_name, req)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {
            "ok": True,
            "pool_name": pool_name,
            "pool_router": status,
            "chain": router.get_chain_payload(),
        }

    @app.post("/api/llm-router/pools/{pool_name}/reorder")
    async def reorder_llm_router_pool(
        pool_name: str, req: RouterPoolReorderRequest
    ) -> dict[str, Any]:
        router = app.state.service.model_router
        try:
            status = router.reorder_router_pool(pool_name, req.models)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {
            "ok": True,
            "pool_name": pool_name,
            "pool_router": status,
            "chain": router.get_chain_payload(),
        }

    @app.post("/api/llm-router/stats/reset")
    async def reset_llm_router_stats(
        model_id: str | None = Query(default=None),
    ) -> dict[str, Any]:
        router = app.state.service.model_router
        try:
            status = router.reset_router_reliability_stats(model_id=model_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {
            "ok": True,
            "pool_router": status,
            "chain": router.get_chain_payload(),
        }

    @app.delete("/api/llm-router/pools/{pool_name}")
    async def delete_llm_router_pool(pool_name: str) -> dict[str, Any]:
        router = app.state.service.model_router
        try:
            status = router.delete_router_pool(pool_name)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {
            "ok": True,
            "deleted": pool_name,
            "pool_router": status,
            "chain": router.get_chain_payload(),
        }

    @app.post("/api/models")
    async def create_model_provider(req: ModelProviderCreateRequest) -> dict[str, Any]:
        router = app.state.service.model_router
        try:
            prov = router.add_provider(req)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {
            "provider": router.serialize_provider(prov),
            "chain": router.get_chain_payload(),
        }

    @app.post("/api/models/fetch")
    async def fetch_provider_models(req: ModelFetchRequest) -> dict[str, Any]:
        router = app.state.service.model_router
        try:
            models = await router.fetch_available_models(
                provider_type=req.provider_type,
                base_url=req.base_url,
                api_key=req.api_key,
                provider_id=req.provider_id,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(
                status_code=502,
                detail=f"Could not fetch models from endpoint: {type(exc).__name__}: {exc}",
            ) from exc
        return {"models": models}

    @app.post("/api/models/reorder")
    async def reorder_model_providers(req: ModelReorderRequest) -> dict[str, Any]:
        router = app.state.service.model_router
        router.reorder_providers(req.ordered_ids)
        return {"chain": router.get_chain_payload()}

    @app.patch("/api/models/{provider_id}")
    async def update_model_provider(
        provider_id: str, req: ModelProviderUpdateRequest
    ) -> dict[str, Any]:
        router = app.state.service.model_router
        try:
            prov = router.update_provider(provider_id, req)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {
            "provider": router.serialize_provider(prov),
            "chain": router.get_chain_payload(),
        }

    @app.delete("/api/models/{provider_id}")
    async def delete_model_provider(provider_id: str) -> dict[str, Any]:
        router = app.state.service.model_router
        try:
            router.delete_provider(provider_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {"deleted": provider_id, "chain": router.get_chain_payload()}

    @app.post("/api/models/{provider_id}/move")
    async def move_model_provider(provider_id: str, req: ModelMoveRequest) -> dict[str, Any]:
        router = app.state.service.model_router
        try:
            router.move_provider(provider_id, req.direction)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {"chain": router.get_chain_payload()}

    @app.post("/api/models/{provider_id}/ping")
    async def ping_model_provider(provider_id: str) -> dict[str, Any]:
        router = app.state.service.model_router
        try:
            res = await router.ping_provider(provider_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {**res, "chain": router.get_chain_payload()}

    # ---- v2.0 Living Soul & Memory Engine (`./data/soul/`) ----

    @app.get("/api/soul")
    async def get_soul() -> dict[str, Any]:
        return app.state.service.soul.get_soul_payload()

    @app.get("/api/soul/timeline/tree")
    async def get_soul_timeline_tree(
        tier: str = "year",
        parent_key: str | None = None,
    ) -> dict[str, Any]:
        try:
            return app.state.service.soul.timeline.list_tree_level(
                tier=tier,
                parent_key=parent_key,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/soul/episodic-log")
    async def get_soul_episodic_jsonl() -> Response:
        path = app.state.service.soul.episodic_path
        content = path.read_text(encoding="utf-8") if path.exists() else ""
        return Response(
            content=content,
            media_type="application/x-ndjson",
            headers={"Cache-Control": "no-store"},
        )

    @app.post("/api/soul/memories")
    async def add_soul_memory(req: AddMemoryRequest) -> dict[str, Any]:
        mem = app.state.service.soul.add_memory(
            req.text, category=req.category, source="user", provider_imprint="Manual Entry"
        )
        return {"memory": mem.model_dump(), "soul": app.state.service.soul.get_soul_payload()}

    @app.delete("/api/soul/memories/{memory_id}")
    async def delete_soul_memory(memory_id: str) -> dict[str, Any]:
        try:
            app.state.service.soul.delete_memory(memory_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {"deleted": memory_id, "soul": app.state.service.soul.get_soul_payload()}

    @app.post("/api/soul/reflect")
    async def trigger_soul_reflection() -> dict[str, Any]:
        return await app.state.service.trigger_soul_reflection()

    @app.post("/api/soul/simulate-isolation")
    async def simulate_isolation(req: SimulateIsolationRequest | None = None) -> dict[str, Any]:
        body = req or SimulateIsolationRequest()
        return await app.state.service.simulate_isolation(
            offline_minutes=body.offline_minutes,
            cabin_fever=body.cabin_fever,
        )

    @app.post("/api/soul/simulate-reconnection")
    async def simulate_reconnection(
        req: SimulateReconnectionRequest | None = None,
    ) -> dict[str, Any]:
        body = req or SimulateReconnectionRequest()
        return await app.state.service.simulate_reconnection(
            offline_minutes=body.offline_minutes,
        )

    # ---- Generic Plugin Declarative UI, Custom Pages & Action Bridge ----

    _ALLOWED_PLUGIN_UI_EXTS = frozenset(
        {".html", ".css", ".js", ".svg", ".png", ".jpg", ".jpeg", ".webp", ".json", ".txt"}
    )

    @app.get("/api/plugins/{plugin_id}/ui/{asset_path:path}")
    async def get_plugin_ui_asset(plugin_id: str, asset_path: str) -> FileResponse:
        svc: ByteSlothService = app.state.service
        lp = svc.plugin_manager.get_plugin(plugin_id)
        if lp is None:
            raise HTTPException(status_code=404, detail=f"Unknown plugin: {plugin_id}")

        ui_root = (lp.plugin_dir / "ui").resolve()
        if not ui_root.is_dir():
            raise HTTPException(status_code=404, detail=f"Plugin '{plugin_id}' has no ui/ directory")

        clean_rel = (asset_path or "index.html").strip().lstrip("/")
        if not clean_rel or "\x00" in clean_rel or ".." in Path(clean_rel).parts:
            raise HTTPException(status_code=400, detail="Invalid UI asset path")

        target = (ui_root / clean_rel).resolve()
        if not target.is_relative_to(ui_root) or not target.is_file():
            raise HTTPException(status_code=404, detail="UI asset not found")

        if target.suffix.lower() not in _ALLOWED_PLUGIN_UI_EXTS:
            raise HTTPException(status_code=403, detail="Disallowed UI asset file type")

        return FileResponse(
            target,
            headers={
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )

    @app.get("/api/plugins/{plugin_id}/view")
    async def get_plugin_ui_view(plugin_id: str) -> dict[str, Any]:
        try:
            return app.state.service.get_plugin_ui_view(plugin_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/plugins/{plugin_id}/action/{action}")
    async def run_plugin_action(
        plugin_id: str,
        action: str,
        req: PluginActionRequest | None = None,
    ) -> dict[str, Any]:
        body = req or PluginActionRequest()
        try:
            return await app.state.service.run_plugin_action(
                plugin_id=plugin_id,
                action=action,
                payload=body.payload,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except (ValueError, NotImplementedError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    return app


app = create_app()
