---
name: slice-character-sprites
description: Deterministically slice raw character portrait sprite sheets into baseline-aligned 100x102 1-bit e-ink PNG sprites with contact-sheet and GIF verification for ByteSloth plugins.
---

# Skill: Slice Character Sprites (`slice-character-sprites`)

Use this skill whenever processing raw sprite sheets (e.g., in `./raw/portraits/`) into production-ready 1-bit monochrome close-up portrait PNG sprites for any ByteSloth plugin (`./plugins/<plugin_id>/sprites/`).

## Standard Pipeline

Run [`scripts/slice_sprites.py`](../../../scripts/slice_sprites.py) from the repository root:

### Mode A: Multi-Pose Sprite Sheet (1 pose per emotion)
```bash
python scripts/slice_sprites.py \
  --input raw/<sheet_filename> \
  --outfit <plugin_id> \
  --output-dir plugins/<plugin_id>/sprites \
  --names <pose1>,<pose2>,<pose3>,<pose4> \
  --merge-radius 15 \
  --mode crisp
```
Then synthesize multi-frame idle animations (`frame_0.png`, `frame_1.png`, `frame_2.png` + animated GIF previews in `./data/anim_previews/`) with:
```bash
python scripts/generate_anim_frames.py
```

### Mode B: Multi-Frame Animation Sheet (`--emotion <name> --frames`)
When a raw sheet contains sequential animation frames for a single emotion, slice directly into `plugins/<plugin_id>/sprites/<emotion>/frame_0.png, frame_1.png, ...` plus `_preview_grid.png` and an animated `_<emotion>_preview.gif`:
```bash
python scripts/slice_sprites.py \
  --input raw/<anim_sheet_filename> \
  --outfit <plugin_id> \
  --emotion <emotion_name> \
  --frames \
  --merge-radius 15 \
  --mode crisp
```

### Key Arguments
- `--input`: Path to the raw white-background sprite sheet (`.jpg`, `.jpeg`, `.png`, `.webp`).
- `--outfit`: Logical outfit/plugin identifier (used for default output path `plugins/<outfit>/sprites` if `--output-dir` is omitted, and for contact-sheet labels).
- `--output-dir`: Optional explicit output directory for sliced 1-bit PNGs and `_preview_grid.png`.
- `--names`: Comma-separated list of target emotion/pose names sorted left-to-right, top-to-bottom.
- `--merge-radius`: Morphological dilation radius in original-sheet pixels (default: `15`) to group detached floating elements (raindrops, confetti, sparkles, sweat drops, `Zzz`, dreidel, exclamation marks) with their parent character pose.
- `--mode`: 1-bit e-ink quantization mode:
  - `crisp` (default): Light unsharp mask + Otsu/ink threshold (`mode="1"`). Best for comic-ink line art; avoids salt-and-pepper dithering noise at `88x96`.
  - `dither`: Background-cleaned light Floyd-Steinberg dithering (`mode="1"`). Best for soft shaded fur or photographic textures.
- `--min-area`: Minimum connected-component area in pixels (default: `4000`) to discard background dust/JPEG specks.
- `--canvas-width` / `--canvas-height`: Target close-up portrait canvas size (default: `100` x `102`, `2px` uniform margin, bottom-baseline aligned).
- `--generate-sleep`: Optional flag to also generate the crisp 1-bit `100x102` `sleep.png` nighttime portrait in the target output directory.

### Verification Checklist (Mandatory After Every Run)
1. Inspect `<output-dir>/_preview_grid.png` visually to confirm:
   - Exact expected number of sprites detected (matches `--names`).
   - Zero cropped limbs, props, raindrops, confetti, clouds, musical notes, or floating effects.
   - All poses share a consistent bottom baseline (no vertical jitter).
   - Every PNG is true 1-bit (`PIL.Image.mode == "1"`) and exact size `100x102`.
2. Compare `--mode crisp` vs `--mode dither` if a new art style introduces halftone gradients or dark shadows.

---

## Standard & Deviation Protocol

Whenever executing this skill reveals a deviation from the standard — such as adjacent poses merging together, detached props getting dropped, muddy dithering on specific textures, or non-standard aspect ratios — you **MUST**:

1. **Fix or tune** the CLI flags or algorithm in `scripts/slice_sprites.py` to resolve the issue cleanly without breaking existing sheets.
2. **Record the lesson** by appending a concise entry under `## Learned Edge Cases & Deviations` below, specifying:
   - **Symptom**
   - **Root Cause**
   - **Updated Standard Rule**

---

## Learned Edge Cases & Deviations

### 1. Tight Adjacent Poses With Overhanging Props (`fc_barcelona`)
- **Symptom:** On `Gemini_Generated_Image_91xsli91xsli91xs (1).jpeg`, the default `--merge-radius 15` expanded bounding boxes across the 13px gap between `celebrating`'s waving flag and `nervous`'s elbow, leaving stray 2–3px corner slivers from the neighbor inside each rectangular crop.
- **Root Cause:** Extracting rectangular bounding boxes directly from `orig_mask` after dilation allowed overlapping rectangles to grab foreground ink from adjacent components.
- **Updated Standard Rule:** `scripts/slice_sprites.py` now labels connected components in `detect_pose_crops()` and masks each crop strictly by its own component label (+2px antialiased edge halo) so neighbors can never bleed across bounding boxes. For sheets with <20px inter-pose gutters, pass `--merge-radius 6`.

### 2. Crisp Ink vs. Floyd-Steinberg Dithering on Halftone Comic Art (`88x96`)
- **Symptom:** Running `--mode dither` on comic-ink sheets with light halftone shading produced grainy salt-and-pepper dots across faces, visors, and hoodies at `88x96` on a 1-bit display.
- **Root Cause:** Error diffusion converts uniform halftone grays into scattered 1-bit speckles that compete with 1px facial outlines at small e-ink resolutions.
- **Updated Standard Rule:** Default to `--mode crisp` (UnsharpMask + clamped Otsu threshold) for ink/comic sprite sheets; reserve `--mode dither` for soft-shaded or photographic inputs.

### 3. Missing Nighttime Sleep Pose in Everyday Hoodie Sheet (`core_hoodie`)
- **Symptom:** The raw everyday hoodie sheet contains 4 poses (`smug`, `shocked`, `bored`, `thumbs_up`) and no dedicated sleeping pose.
- **Root Cause:** Nighttime sleep mode (`00:30`–`07:30`) requires a dedicated `sleep.png` sprite for inverted dark-mode rendering.
- **Updated Standard Rule:** Pass `--generate-sleep` when slicing `core_hoodie` to generate a matching supersampled 1-bit `88x96` sleeping cyber-sloth sprite (`sleep.png`) automatically.

### 4. Multi-Frame Animation Upgrade (`v1.1` — `frame_0.png .. frame_N.png` + GIF Verification)
- **Symptom:** Static single-frame sprites made the cyber-sloth appear frozen on the live dashboard and e-ink display, while naive full-image shifting caused floating feet or overlapped overlays on `sleep`.
- **Root Cause:** Single-frame PNGs cannot capture localized breathing, flickering menorah flames, blinking visor LEDs, or falling rain without per-frame sprite bitmaps.
- **Updated Standard Rule:** Every emotion now lives in `sprites/<emotion>/frame_0.png .. frame_3.png` (backwards-compatible with flat `<emotion>.png`). Use `--emotion <name> --frames` in `scripts/slice_sprites.py` for hand-drawn animation sheets (emitting `_preview_grid.png` + `_<emotion>_preview.gif`), or run `scripts/generate_anim_frames.py` to synthesize 4-frame expressive animations and verify `./data/anim_previews/*.gif`.

### 5. Close-Up Portrait Standard (`v1.3` — `100x102` Viewport)
- **Symptom:** Full-body `88x96` sprites left facial expressions, AR visor HUD icons (`<3`, `<+>`, skull, equalizer bars, menorah), and hand gestures small on the 2.13" e-ink screen.
- **Root Cause:** Scaling full-body artwork into `88px` width devoted too few pixels to the sloth's head, exposed eye, and AR visor lens.
- **Updated Standard Rule:** Default viewport in `scripts/slice_sprites.py` is now **`100x102` px** (`2px` margin, bottom-baseline aligned) using close-up bust portraits from `./raw/portraits/`, leaving `142x102` px on the right for captions in the `250x122` e-ink canvas.

### 6. Resolution-Proportional `--merge-radius` on Compact `1344x756` Portrait Sheets (`core_hoodie`)
- **Symptom:** Running `--merge-radius 15` (or `12`) on `1344x756` 4-pose portrait sheets (`core_hoodie_daily.jpg` / `core_hoodie_moods.jpg`) bridged adjacent poses into 1–3 merged blobs instead of 4.
- **Root Cause:** Inter-pose gutters on `1344px`-wide sheets are ~half the pixel width of `2816px`-wide sheets, so a fixed pixel dilation radius of `12–15px` expands across the gutter.
- **Updated Standard Rule:** Scale `--merge-radius` proportionally to sheet width: use `--merge-radius 15` for `~2800px` wide sheets and `--merge-radius 7` for `~1344px` wide sheets so detached props (lightbulb, `Zzz`, sweat drops, shock burst) stay grouped without bridging adjacent poses.

### 7. Colored 3x3 Grid Sheets With Graph-Paper Backgrounds & Text Labels (`tarantino_fan`)
- **Symptom:** Standard grayscale Otsu thresholding or Floyd-Steinberg dithering on full-color comic sheets with faint light-gray graph-paper backgrounds and per-cell header/subtitle text (`BASE / IDLE`, `01. IDLE / COFFEE`) produced muddy gray dithered clothing and risked capturing grid lines or text banners.
- **Root Cause:** Graph-paper lines (`luma ~210-235`, low chroma) and mid-tone colored fills (`luma ~90-180`) fall inside global threshold ranges, while divider borders can fool naive top/bottom whitespace scans.
- **Updated Standard Rule:** For colored grid sheets with text labels, split on detected divider lines (trimmed `+18px` inside each cell), flood-fill background from cell borders using low-chroma bright mask (`luma >= 185` & `chroma <= 22`) to preserve interior white clothing/props, keep **only the largest connected component** to strip top/bottom labels deterministically, and preserve crisp comic outlines before downscaling (`luma < 64` for solid black ink/suits, `(blur - luma) > 30` for dark outlines on colored fabrics, and `(luma > blur + 24)` for interior lapel/clapperboard highlights).




