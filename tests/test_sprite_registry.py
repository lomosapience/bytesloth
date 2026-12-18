"""Tests for the shared, plugin-aware SpriteRegistry (auto-discovery, manifests, cross-plugin reuse, API)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image

from app.config import Settings
from app.core.plugin_base import PluginContext
from app.core.plugin_manager import PluginManager, ResolvedContext
from app.core.renderer import FrameRenderer
from app.core.service import ByteSlothService
from app.core.sprite_registry import SpriteRegistry
from app.main import create_app
from app.models import ActiveFrameState

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _write_1bit_png(path: Path, *, fill: int = 0) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("1", (100, 102), 1)
    if fill == 0:
        # Draw a crisp black square marker so we can verify pixels rendered cleanly
        for y in range(20, 80):
            for x in range(20, 80):
                img.putpixel((x, y), 0)
    img.save(path, format="PNG")


def test_sprite_registry_discovers_assets_core_packs_and_manifests(tmp_path: Path) -> None:
    assets_dir = tmp_path / "assets" / "sprites"

    # 1. Shared core sprites (`assets/sprites/core/`) with `sprites.yaml`
    core_dir = assets_dir / "core"
    _write_1bit_png(core_dir / "idle_coffee.png")
    _write_1bit_png(core_dir / "shield_up.png")
    (core_dir / "sprites.yaml").write_text(
        """
idle_coffee:
  file: "idle_coffee.png"
  moods: ["chill", "cozy"]
  tags: ["coffee", "hoodie"]
  description: "Base sloth holding coffee mug."
shield_up:
  file: "shield_up.png"
  moods: ["alert", "defensive"]
  tags: ["security", "shield"]
evil_traversal:
  file: "../../etc/passwd"
  moods: ["bad"]
""",
        encoding="utf-8",
    )

    # 2. Migrated/shared pack (`assets/sprites/tarantino/`) with `sprites.json`
    qt_dir = assets_dir / "tarantino"
    _write_1bit_png(qt_dir / "pulp_fiction.png")
    (qt_dir / "sprites.json").write_text(
        json.dumps(
            {
                "pulp_fiction": {
                    "file": "pulp_fiction.png",
                    "moods": ["cool", "smug"],
                    "tags": ["tarantino", "suit", "briefcase"],
                    "description": "Vincent Vega sloth with dark shades.",
                }
            }
        ),
        encoding="utf-8",
    )

    reg = SpriteRegistry(assets_sprites_dir=assets_dir)
    count = reg.rebuild(plugins=[])
    assert count == 3  # evil_traversal safely rejected!
    assert reg.get("core", "evil_traversal") is None

    # Lookup by qualified ID, mood, and tags
    pf = reg.get_qualified("tarantino:pulp_fiction")
    assert pf is not None
    assert pf.source == "assets_pack"
    assert "cool" in pf.moods
    assert "briefcase" in pf.tags

    assert [e.qualified_id for e in reg.find_by_mood("cool")] == ["tarantino:pulp_fiction"]
    assert [e.qualified_id for e in reg.find_by_tags(["tarantino", "suit"], match_all=True)] == [
        "tarantino:pulp_fiction"
    ]
    assert [e.qualified_id for e in reg.find_by_mood("cozy")] == ["core:idle_coffee"]

    # Cross-plugin resolution works by qualified ref, unqualified ID, and mood alias
    assert reg.resolve("any_plugin", "tarantino:pulp_fiction").qualified_id == "tarantino:pulp_fiction"
    assert reg.resolve("any_plugin", "idle_coffee").qualified_id == "core:idle_coffee"
    assert reg.resolve("any_plugin", "defensive").qualified_id == "core:shield_up"


def test_plugin_manager_shared_pool_cross_plugin_render_hot_reload_and_api(tmp_path: Path) -> None:
    plugins_dir = tmp_path / "plugins"
    shutil.copytree(PROJECT_ROOT / "plugins", plugins_dir)

    # Add a shared `assets/sprites/tarantino/` sprite pack alongside plugins
    qt_dir = tmp_path / "assets" / "sprites" / "tarantino"
    _write_1bit_png(qt_dir / "pulp_fiction.png")
    (qt_dir / "sprites.yaml").write_text(
        """
pulp_fiction:
  file: "pulp_fiction.png"
  moods: ["cool", "cinema"]
  tags: ["tarantino", "suit", "briefcase"]
""",
        encoding="utf-8",
    )

    settings = Settings(
        display_backend="mock",
        gemini_api_key="",
        plugins_dir=str(plugins_dir),
        data_dir=str(tmp_path / "data"),
        hub_registry_dir=str(PROJECT_ROOT / "hub_registry"),
    )
    pm = PluginManager(settings)
    pm.update_plugin("weather_outfits", enabled=False)
    pm.update_plugin("system_vitals", new_settings={"check_connectivity": False})
    pm.update_plugin("swedish_fika", new_settings={"enable_winter_blues": False})

    # All 44 built-in plugin sprites + 1 shared tarantino sprite indexed automatically
    assert len(pm.sprite_registry) == 45
    assert pm.sprite_registry.get("tarantino", "pulp_fiction") is not None
    assert pm.sprite_registry.get("core_hoodie", "smug") is not None

    # Cross-plugin reuse directly through FrameRenderer (zero renderer code changes!)
    renderer = FrameRenderer(pm)
    ctx = ResolvedContext(
        timestamp_iso="2026-12-18T18:00:00+01:00",
        local_time_str="18:00",
        local_date_str="2026-12-18",
        day_of_week="Friday",
        hour=18,
        active_plugin_id="core_hoodie",
        active_plugin_name="Core Hoodie",
        active_context=PluginContext(badge="CINEMA", summary="Cross-plugin sprite test"),
    )
    img_q = renderer.render(
        ActiveFrameState(
            plugin_id="core_hoodie",
            plugin_name="Core Hoodie",
            emotion="tarantino:pulp_fiction",
            caption="Borrowing Pulp Fiction sprite cleanly.",
            badge="CINEMA",
        ),
        ctx,
    )
    assert img_q.size == (250, 122)
    assert img_q.mode == "1"

    # Mood-based resolution also finds the shared sprite cleanly
    ns, sid = pm.coerce_sprite("core_hoodie", "cinema")
    assert (ns, sid) == ("tarantino", "pulp_fiction")

    # Adding a brand-new plugin sprite and hot-reloading automatically indexes it!
    new_plugin_dir = plugins_dir / "neon_dj"
    new_plugin_dir.mkdir()
    (new_plugin_dir / "plugin.yaml").write_text(
        """
id: neon_dj
name: Neon DJ
version: "1.0.0"
priority: 40
sprites:
  laser_jam:
    description: "Sloth spinning neon vinyl."
    moods: ["party", "groovy"]
    tags: ["music", "neon"]
""",
        encoding="utf-8",
    )
    (new_plugin_dir / "provider.py").write_text(
        """
from app.core.plugin_base import BasePlugin
class Plugin(BasePlugin):
    async def fetch_context(self, now, settings):
        return None
""",
        encoding="utf-8",
    )
    _write_1bit_png(new_plugin_dir / "sprites" / "laser_jam" / "frame_0.png")
    pm.reload_plugins()

    assert pm.sprite_registry.get("neon_dj", "laser_jam") is not None
    assert [e.qualified_id for e in pm.sprite_registry.find_by_mood("groovy")] == ["neon_dj:laser_jam"]
    assert [e.qualified_id for e in pm.sprite_registry.find_by_tags(["neon"])] == ["neon_dj:laser_jam"]

    # GET /api/sprites exposes the shared pool with filters & PluginRuntime attaches sprite_registry
    service = ByteSlothService(settings, plugin_manager=pm)
    assert pm.get_plugin("core_hoodie").plugin.runtime.sprite_registry is pm.sprite_registry
    app = create_app(settings, service=service, run_scheduler=False)
    with TestClient(app) as client:
        r_all = client.get("/api/sprites")
        assert r_all.status_code == 200
        assert r_all.json()["count"] == 46

        r_mood = client.get("/api/sprites?mood=groovy")
        assert r_mood.status_code == 200
        assert [s["qualified_id"] for s in r_mood.json()["sprites"]] == ["neon_dj:laser_jam"]

        r_tag = client.get("/api/sprites?tag=briefcase")
        assert r_tag.status_code == 200
        assert [s["qualified_id"] for s in r_tag.json()["sprites"]] == ["tarantino:pulp_fiction"]


def test_sloth_brain_chooses_cross_plugin_sprite_from_shared_pool(tmp_path: Path) -> None:
    import asyncio
    import httpx
    from app.core.brain import SlothBrain
    from app.core.model_router import ModelRouter

    plugins_dir = tmp_path / "plugins"
    shutil.copytree(PROJECT_ROOT / "plugins", plugins_dir)

    qt_dir = tmp_path / "assets" / "sprites" / "tarantino"
    _write_1bit_png(qt_dir / "pulp_fiction.png")
    (qt_dir / "sprites.yaml").write_text(
        """
pulp_fiction:
  file: "pulp_fiction.png"
  moods: ["cool", "cinema"]
  tags: ["tarantino", "briefcase"]
  description: "Vincent Vega sloth with dark shades."
""",
        encoding="utf-8",
    )

    captured_prompts: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json={"data": [{"id": "qwen2.5:7b"}]})
        body = json.loads(request.content.decode("utf-8"))
        prompt = str(body.get("messages", [{}])[-1].get("content", ""))
        captured_prompts.append(prompt)
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": json.dumps(
                                {
                                    "emotion": "tarantino:pulp_fiction",
                                    "caption": "Channeling Vincent Vega energy on the desk today.",
                                    "memory_note": "",
                                    "reason": "Borrowed Pulp Fiction sprite from shared pool.",
                                }
                            ),
                        }
                    }
                ]
            },
        )

    settings = Settings(
        display_backend="mock",
        gemini_api_key="",
        llm_base_url="http://pi5.local/v1",
        llm_model="qwen2.5:7b",
        plugins_dir=str(plugins_dir),
        data_dir=str(tmp_path / "data"),
        hub_registry_dir=str(PROJECT_ROOT / "hub_registry"),
    )
    pm = PluginManager(settings)
    router = ModelRouter(settings, http_transport=httpx.MockTransport(handler))
    brain = SlothBrain(settings, model_router=router, sprite_registry=pm.sprite_registry)

    core_lp = pm.get_plugin("core_hoodie")
    ctx_idle = ResolvedContext(
        timestamp_iso="2026-12-18T18:00:00+01:00",
        local_time_str="18:00",
        local_date_str="2026-12-18",
        day_of_week="Friday",
        hour=18,
        active_plugin_id="core_hoodie",
        active_plugin_name="Core Hoodie",
        active_context=PluginContext(badge="DESK", summary="Evening chill"),
    )

    res = asyncio.run(brain.decide(ctx_idle, core_lp, recent_captions=[]))
    assert res.used_llm is True
    assert res.frame_state.emotion == "tarantino:pulp_fiction"
    assert captured_prompts
    assert "Optional Shared Sprite Pool" in captured_prompts[0]
    assert "tarantino:pulp_fiction" in captured_prompts[0]
    assert "system_vitals:overheat" not in captured_prompts[0]

    # Renderer renders the borrowed cross-plugin sprite seamlessly
    rendered = FrameRenderer(pm).render(res.frame_state, ctx_idle)
    assert rendered.size == (250, 122)
    assert rendered.mode == "1"

    # Role-locked context (`MUST choose emotion='coffee'`) ignores cross-plugin override
    ctx_locked = ResolvedContext(
        timestamp_iso="2026-12-18T09:00:00+01:00",
        local_time_str="09:00",
        local_date_str="2026-12-18",
        day_of_week="Friday",
        hour=9,
        active_plugin_id="core_hoodie",
        active_plugin_name="Core Hoodie",
        active_context=PluginContext(
            badge="COFFEE",
            summary="Morning espresso",
            details="MUST choose emotion='coffee'.",
            preferred_emotion="coffee",
        ),
    )
    res_locked = asyncio.run(brain.decide(ctx_locked, core_lp, recent_captions=[]))
    assert res_locked.frame_state.emotion == "coffee"


def test_rank_sprites_relevance_and_zero_alphabetical_starvation(tmp_path: Path) -> None:
    assets_dir = tmp_path / "assets" / "sprites"

    # Populate 18 early-alphabet dummy packs (5 sprites each = 90 sprites) + late-alphabet tarantino_fan & fc_barcelona
    for i in range(18):
        pack = assets_dir / f"a_pack_{i:02d}"
        for j in range(5):
            _write_1bit_png(pack / f"pose_{j}.png")

    barca = assets_dir / "fc_barcelona"
    _write_1bit_png(barca / "celebrating.png")
    (barca / "sprites.yaml").write_text(
        'celebrating:\n  file: "celebrating.png"\n  description: "FC Barcelona fan cheering a goal."\n',
        encoding="utf-8",
    )

    qt = assets_dir / "tarantino_fan"
    for name in ("director_qt", "django", "hollywood_1969", "idle_coffee", "inglourious", "jackie_brown", "kill_bill", "pulp_fiction", "reservoir_dogs"):
        _write_1bit_png(qt / f"{name}.png")
    (qt / "sprites.yaml").write_text(
        """
kill_bill:
  file: "kill_bill.png"
  description: "The Bride sloth in a striped martial-arts tracksuit, headband, and wooden sword."
pulp_fiction:
  file: "pulp_fiction.png"
  description: "Vincent Vega sloth in a black suit, dark shades, and glowing briefcase."
director_qt:
  file: "director_qt.png"
  description: "Director QT sloth in a Red Apple cap holding a clapperboard."
""",
        encoding="utf-8",
    )

    reg = SpriteRegistry(assets_sprites_dir=assets_dir)
    assert reg.rebuild(plugins=[]) >= 100

    # 1. Asking about samurai swords ranks tarantino_fan:kill_bill #1 even in a 100-sprite pool!
    ranked_sword = reg.rank_sprites("Do you like samurai swords?", limit=16)
    assert ranked_sword[0].qualified_id == "tarantino_fan:kill_bill"

    # 2. Asking about Butch Coolidge / Pulp Fiction puts tarantino_fan:pulp_fiction at the top!
    ranked_butch = reg.rank_sprites("Do you know what Butch Coolidge means in Pulp Fiction?", limit=16)
    assert ranked_butch[0].qualified_id == "tarantino_fan:pulp_fiction"

    # 3. Asking about Real Madrid surfaces fc_barcelona:celebrating at #1!
    ranked_barca = reg.rank_sprites("Do you like Real Madrid?", limit=16)
    assert ranked_barca[0].qualified_id == "fc_barcelona:celebrating"

    # 4. Zero alphabetical starvation: rotating `rotation_seed` exposes late-alphabet `tarantino_fan` even with no query!
    seen_qt = set()
    for seed in range(25):
        for e in reg.rank_sprites("", limit=12, rotation_seed=seed):
            if e.namespace == "tarantino_fan":
                seen_qt.add(e.sprite_id)
    assert "kill_bill" in seen_qt
    assert "pulp_fiction" in seen_qt
    assert len(seen_qt) >= 5
