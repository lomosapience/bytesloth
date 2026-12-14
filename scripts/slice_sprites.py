#!/usr/bin/env python3
"""Deterministic 1-bit sprite sheet slicer for ByteSloth e-ink plugins.

Pipeline:
1. Load raw sprite sheet and convert to grayscale.
2. Apply morphological dilation/closing (`--merge-radius`) so detached floating
   elements (confetti, raindrops, sweat drops, Zzz, sparkles, dreidel) remain
   grouped with their parent character pose.
3. Extract connected-component bounding boxes, filter tiny noise below
   `--min-area`, and sort in reading order (top-to-bottom rows, left-to-right).
4. Normalize each pose proportionally inside `88x96` px (`2px` margin) aligned
   to a uniform bottom baseline so switching emotions never jitters vertically.
5. Quantize to true 1-bit (`mode="1"`) using `--mode crisp` (unsharp mask +
   Otsu/ink threshold) or `--mode dither` (light Floyd-Steinberg dithering).
6. Save `<name>.png` sprites plus a labeled 2x `_preview_grid.png` contact sheet.
"""

from __future__ import annotations

import argparse
from collections import deque
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_WIDTH = 100
DEFAULT_HEIGHT = 102
DEFAULT_MARGIN = 2
FOREGROUND_THRESHOLD = 235


def _otsu_threshold(gray_arr: np.ndarray) -> int:
    """Compute Otsu global threshold on grayscale array, clamped to ink-safe bounds."""
    hist, _ = np.histogram(gray_arr.ravel(), bins=256, range=(0, 256))
    total = gray_arr.size
    if total == 0:
        return 175

    sum_total = float(np.dot(np.arange(256), hist))
    sum_b = 0.0
    weight_b = 0
    max_var = -1.0
    threshold = 175

    for t in range(256):
        weight_b += int(hist[t])
        if weight_b == 0:
            continue
        weight_f = total - weight_b
        if weight_f == 0:
            break
        sum_b += float(t * hist[t])
        mean_b = sum_b / weight_b
        mean_f = (sum_total - sum_b) / weight_f
        between_var = float(weight_b) * float(weight_f) * ((mean_b - mean_f) ** 2)
        if between_var > max_var:
            max_var = between_var
            threshold = t

    # Clamp so bright paper backgrounds stay pure white and crisp ink strokes stay solid black
    return int(max(145, min(190, threshold)))


def _morphological_dilate(mask: np.ndarray, radius: int) -> np.ndarray:
    """Fast binary dilation via PIL MaxFilter (works cleanly without OpenCV/SciPy)."""
    if radius <= 0:
        return mask
    # Work on a 2x downsampled mask for speed when sheet is large (>1200px)
    h, w = mask.shape
    scale = 2 if max(h, w) > 1200 else 1
    if scale > 1:
        small_img = Image.fromarray((mask.astype(np.uint8) * 255), mode="L").resize(
            (max(1, w // scale), max(1, h // scale)), Image.Resampling.NEAREST
        )
        eff_r = max(1, round(radius / scale))
    else:
        small_img = Image.fromarray((mask.astype(np.uint8) * 255), mode="L")
        eff_r = radius

    # PIL MaxFilter requires an odd kernel size >= 3
    k = eff_r * 2 + 1
    # Apply separable-like iterative 3x3 or direct MaxFilter (cap single pass kernel at 15)
    remaining = eff_r
    cur = small_img
    while remaining > 0:
        step = min(remaining, 7)
        cur = cur.filter(ImageFilter.MaxFilter(size=step * 2 + 1))
        remaining -= step

    if scale > 1:
        cur = cur.resize((w, h), Image.Resampling.NEAREST)
    return np.asarray(cur, dtype=np.uint8) > 0


def _connected_components_boxes(
    dilated_mask: np.ndarray, orig_mask: np.ndarray, min_area: int
) -> list[tuple[int, int, int, int, np.ndarray]]:
    """Extract tight original-ink bounding boxes + per-component ink masks from ``dilated_mask``.

    Using each component's exact pixel mask (rather than its full rectangular bounds on
    ``orig_mask``) prevents corner pixels of tightly spaced adjacent poses (such as a
    flag overhanging a neighbor's elbow) from bleeding into the wrong sprite crop.
    """
    h, w = dilated_mask.shape
    step = max(1, w // 680)
    ds = dilated_mask[::step, ::step]
    dh, dw = ds.shape
    labels = np.zeros((dh, dw), dtype=np.int32)

    comp_id = 0
    comp_bounds: dict[int, tuple[int, int, int, int]] = {}
    ys_all, xs_all = np.where(ds)

    for start_y, start_x in zip(ys_all.tolist(), xs_all.tolist()):
        if labels[start_y, start_x] != 0:
            continue
        comp_id += 1
        queue: deque[tuple[int, int]] = deque([(start_y, start_x)])
        labels[start_y, start_x] = comp_id
        min_x = max_x = start_x
        min_y = max_y = start_y

        while queue:
            cy, cx = queue.popleft()
            if cx < min_x:
                min_x = cx
            if cx > max_x:
                max_x = cx
            if cy < min_y:
                min_y = cy
            if cy > max_y:
                max_y = cy

            for ny, nx in ((cy - 1, cx), (cy + 1, cx), (cy, cx - 1), (cy, cx + 1)):
                if 0 <= ny < dh and 0 <= nx < dw and ds[ny, nx] and labels[ny, nx] == 0:
                    labels[ny, nx] = comp_id
                    queue.append((ny, nx))

        comp_bounds[comp_id] = (min_x, min_y, max_x, max_y)

    # Upsample label map cleanly to full resolution so every original ink pixel maps to 1 component
    full_labels = np.repeat(np.repeat(labels, step, axis=0), step, axis=1)[:h, :w]

    results: list[tuple[int, int, int, int, np.ndarray]] = []
    for cid, (min_x, min_y, max_x, max_y) in comp_bounds.items():
        fx0 = max(0, min_x * step)
        fy0 = max(0, min_y * step)
        fx1 = min(w, (max_x + 1) * step)
        fy1 = min(h, (max_y + 1) * step)

        comp_ink = orig_mask[fy0:fy1, fx0:fx1] & (full_labels[fy0:fy1, fx0:fx1] == cid)
        if not comp_ink.any():
            continue
        ink_ys = np.where(comp_ink.any(axis=1))[0]
        ink_xs = np.where(comp_ink.any(axis=0))[0]
        bx0 = fx0 + int(ink_xs[0])
        bx1 = fx0 + int(ink_xs[-1]) + 1
        by0 = fy0 + int(ink_ys[0])
        by1 = fy0 + int(ink_ys[-1]) + 1

        area = (bx1 - bx0) * (by1 - by0)
        if area >= min_area:
            tight_mask = orig_mask[by0:by1, bx0:bx1] & (full_labels[by0:by1, bx0:bx1] == cid)
            results.append((bx0, by0, bx1, by1, tight_mask))

    return _sort_reading_order_items(results)


def _sort_reading_order_items(
    items: list[tuple[int, int, int, int, np.ndarray]]
) -> list[tuple[int, int, int, int, np.ndarray]]:
    """Sort items top-to-bottom by row band, then left-to-right within each row."""
    if not items:
        return []
    avg_h = sum(b[3] - b[1] for b in items) / len(items)
    row_tol = avg_h * 0.5

    sorted_y = sorted(items, key=lambda b: (b[1] + b[3]) / 2.0)
    rows: list[list[tuple[int, int, int, int, np.ndarray]]] = []
    for item in sorted_y:
        cy = (item[1] + item[3]) / 2.0
        placed = False
        for row in rows:
            row_cy = sum((r[1] + r[3]) / 2.0 for r in row) / len(row)
            if abs(cy - row_cy) <= row_tol:
                row.append(item)
                placed = True
                break
        if not placed:
            rows.append([item])

    ordered: list[tuple[int, int, int, int, np.ndarray]] = []
    for row in rows:
        ordered.extend(sorted(row, key=lambda b: b[0]))
    return ordered


def _merge_floating_fragments(
    items: list[tuple[int, int, int, int, np.ndarray]], expected_count: int | None
) -> list[tuple[int, int, int, int, np.ndarray]]:
    """Absorb extra detached prop fragments into their nearest main pose without grabbing other poses."""
    if not expected_count or len(items) <= expected_count:
        return items

    working = list(items)
    while len(working) > expected_count:
        smallest_idx = min(
            range(len(working)),
            key=lambda i: (working[i][2] - working[i][0]) * (working[i][3] - working[i][1]),
        )
        sb = working.pop(smallest_idx)
        scx = (sb[0] + sb[2]) / 2.0
        scy = (sb[1] + sb[3]) / 2.0

        def box_dist(b: tuple[int, int, int, int, np.ndarray]) -> float:
            dx = max(b[0] - sb[2], sb[0] - b[2], 0)
            dy = max(b[1] - sb[3], sb[1] - b[3], 0)
            if dx == 0 and dy == 0:
                return abs((b[0] + b[2]) / 2.0 - scx) + abs((b[1] + b[3]) / 2.0 - scy)
            return float((dx * dx + dy * dy) ** 0.5)

        nearest_idx = min(range(len(working)), key=lambda i: box_dist(working[i]))
        nb = working[nearest_idx]
        nx0, ny0 = min(nb[0], sb[0]), min(nb[1], sb[1])
        nx1, ny1 = max(nb[2], sb[2]), max(nb[3], sb[3])
        merged_mask = np.zeros((ny1 - ny0, nx1 - nx0), dtype=np.bool_)
        merged_mask[nb[1] - ny0 : nb[3] - ny0, nb[0] - nx0 : nb[2] - nx0] |= nb[4]
        merged_mask[sb[1] - ny0 : sb[3] - ny0, sb[0] - nx0 : sb[2] - nx0] |= sb[4]
        working[nearest_idx] = (nx0, ny0, nx1, ny1, merged_mask)

    return _sort_reading_order_items(working)


def detect_pose_crops(
    gray_img: Image.Image,
    *,
    merge_radius: int = 15,
    min_area: int = 4000,
    expected_count: int | None = None,
) -> list[tuple[tuple[int, int, int, int], Image.Image]]:
    """Detect character crops using morphological dilation + pixel-masked connected components."""
    arr = np.asarray(gray_img, dtype=np.uint8)
    orig_mask = arr < FOREGROUND_THRESHOLD
    if not orig_mask.any():
        raise ValueError("No foreground ink pixels detected in sprite sheet.")

    dilated = _morphological_dilate(orig_mask, radius=merge_radius)
    items = _connected_components_boxes(dilated, orig_mask, min_area=min_area)

    if expected_count and len(items) > expected_count:
        items = _merge_floating_fragments(items, expected_count=expected_count)

    crops: list[tuple[tuple[int, int, int, int], Image.Image]] = []
    for bx0, by0, bx1, by1, comp_mask in items:
        patch = arr[by0:by1, bx0:bx1].copy()
        # Keep only pixels belonging to this component (plus 1px halo for antialiased edges)
        halo = _morphological_dilate(comp_mask, radius=2)
        patch[~halo] = 255
        crops.append(((bx0, by0, bx1, by1), Image.fromarray(patch, mode="L")))
    return crops


def normalize_sprite(
    crop: Image.Image,
    *,
    width: int = DEFAULT_WIDTH,
    height: int = DEFAULT_HEIGHT,
    margin: int = DEFAULT_MARGIN,
    mode: str = "crisp",
) -> Image.Image:
    """Scale pose into width x height with uniform bottom baseline and quantize to 1-bit."""
    max_w = width - 2 * margin
    max_h = height - 2 * margin
    scale = min(max_w / crop.width, max_h / crop.height)
    new_w = max(1, round(crop.width * scale))
    new_h = max(1, round(crop.height * scale))

    resized = crop.resize((new_w, new_h), Image.Resampling.LANCZOS)
    canvas = Image.new("L", (width, height), 255)
    offset_x = (width - new_w) // 2
    # Bottom-baseline alignment prevents vertical jitter when switching emotions
    offset_y = height - margin - new_h
    canvas.paste(resized, (offset_x, offset_y))

    if mode == "dither":
        # Push near-white paper to pure 255 before Floyd-Steinberg dithering to avoid background speckles
        arr = np.asarray(canvas, dtype=np.float32)
        arr = np.clip((arr - 18.0) * (255.0 / 208.0), 0, 255).astype(np.uint8)
        return Image.fromarray(arr, mode="L").convert("1", dither=Image.Dither.FLOYDSTEINBERG)

    # Crisp ink mode: subtle unsharp mask + Otsu threshold for clean 1-bit e-ink outlines
    sharpened = canvas.filter(ImageFilter.UnsharpMask(radius=1.0, percent=120, threshold=3))
    thresh = _otsu_threshold(np.asarray(sharpened, dtype=np.uint8))
    return sharpened.point(lambda p: 255 if p > thresh else 0, mode="1")


def generate_sleep_sprite(
    width: int = DEFAULT_WIDTH,
    height: int = DEFAULT_HEIGHT,
    margin: int = DEFAULT_MARGIN,
    mode: str = "crisp",
) -> Image.Image:
    """Generate a cohesive comic-ink sleeping cyber-sloth 1-bit portrait (100x102)."""
    w, h = 600, 612
    img = Image.new("L", (w, h), 255)
    d = ImageDraw.Draw(img)
    ink, white, stroke = 0, 255, 14

    # Desk baseline
    d.line([(20, 520), (508, 520)], fill=ink, width=12)

    # Curled hoodie torso resting on desk
    d.rounded_rectangle([54, 310, 434, 520], radius=102, fill=white, outline=ink, width=stroke)
    d.arc([62, 252, 412, 444], start=180, end=360, fill=ink, width=stroke)
    d.chord([104, 300, 386, 428], start=190, end=350, fill=white, outline=ink, width=stroke)

    # Head tilted peacefully
    d.ellipse([118, 174, 376, 408], fill=white, outline=ink, width=stroke)
    d.polygon([(216, 180), (242, 138), (260, 174)], fill=white, outline=ink)
    d.line([(216, 180), (242, 138), (260, 174)], fill=ink, width=12, joint="curve")
    d.line([(250, 174), (278, 150), (288, 182)], fill=ink, width=11, joint="curve")

    # Face mask & eye patches
    d.ellipse([146, 218, 348, 388], fill=white, outline=ink, width=9)
    d.ellipse([152, 254, 232, 320], fill=ink)
    d.ellipse([268, 256, 344, 322], fill=ink)

    # Standby cyber visor over left eye
    d.line([(120, 276), (160, 276)], fill=ink, width=14)
    d.rounded_rectangle([148, 250, 238, 318], radius=16, fill=ink, outline=ink, width=8)
    d.rounded_rectangle([162, 264, 224, 304], radius=10, fill=white, outline=ink, width=6)
    d.line([(176, 286), (210, 286)], fill=ink, width=10)

    # Closed happy right eye
    d.arc([282, 272, 330, 308], start=15, end=165, fill=white, width=10)

    # Nose & peaceful smile
    d.ellipse([230, 298, 272, 328], fill=ink)
    d.arc([218, 324, 284, 358], start=20, end=160, fill=ink, width=9)

    # Folded hoodie arms & claws
    d.rounded_rectangle([64, 392, 326, 520], radius=60, fill=white, outline=ink, width=stroke)
    d.rounded_rectangle([226, 402, 438, 520], radius=56, fill=white, outline=ink, width=stroke)
    for cx in (246, 268, 290):
        d.line([(cx, 448), (cx - 10, 492)], fill=ink, width=9)

    # Hoodie drawstring
    d.line([(188, 416), (178, 480)], fill=ink, width=9)
    d.ellipse([170, 474, 186, 490], fill=ink)

    # Comic Zzz + crescent moon + stars
    def draw_z(x0: int, y0: int, sz: int, lw: int) -> None:
        d.line([(x0, y0), (x0 + sz, y0)], fill=ink, width=lw)
        d.line([(x0 + sz, y0), (x0, y0 + sz)], fill=ink, width=lw)
        d.line([(x0, y0 + sz), (x0 + sz, y0 + sz)], fill=ink, width=lw)

    draw_z(362, 182, 32, 10)
    draw_z(402, 118, 44, 12)
    draw_z(446, 42, 56, 14)

    d.ellipse([36, 46, 114, 124], fill=ink)
    d.ellipse([58, 38, 126, 110], fill=white)
    for sx, sy, r in [(140, 76, 12), (388, 48, 10)]:
        d.line([(sx - r, sy), (sx + r, sy)], fill=ink, width=7)
        d.line([(sx, sy - r), (sx, sy + r)], fill=ink, width=7)

    arr = np.asarray(img, dtype=np.uint8)
    mask = arr < FOREGROUND_THRESHOLD
    ys = np.where(mask.any(axis=1))[0]
    xs = np.where(mask.any(axis=0))[0]
    crop = img.crop((int(xs[0]), int(ys[0]), int(xs[-1]) + 1, int(ys[-1]) + 1))
    return normalize_sprite(crop, width=width, height=height, margin=margin, mode=mode)


def save_preview_grid(
    sprites: list[tuple[str, Image.Image]],
    out_path: Path,
    *,
    width: int = DEFAULT_WIDTH,
    height: int = DEFAULT_HEIGHT,
) -> None:
    """Create a 2x pixel-sharp labeled contact sheet (`_preview_grid.png`) for visual inspection."""
    if not sprites:
        return
    cols = min(4, len(sprites))
    rows = (len(sprites) + cols - 1) // cols
    cell_w = width + 18
    cell_h = height + 20

    grid = Image.new("L", (cols * cell_w + 8, rows * cell_h + 8), 215)
    draw = ImageDraw.Draw(grid)

    for idx, (label, spr) in enumerate(sprites):
        r, c = divmod(idx, cols)
        x0 = 4 + c * cell_w
        y0 = 4 + r * cell_h
        grid.paste(spr.convert("L"), (x0 + 9, y0 + 2))
        # Subtle baseline guide ticks outside sprite border
        draw.line([(x0 + 4, y0 + height), (x0 + 7, y0 + height)], fill=60)
        draw.line([(x0 + 9 + width + 1, y0 + height), (x0 + 9 + width + 4, y0 + height)], fill=60)
        draw.text((x0 + 6, y0 + height + 5), label[:16], fill=0)

    scaled = grid.resize((grid.width * 2, grid.height * 2), Image.Resampling.NEAREST)
    scaled.save(out_path, format="PNG", optimize=True)


def _display_path(path: Path) -> str:
    try:
        return str(path.relative_to(PROJECT_ROOT))
    except ValueError:
        return str(path)


def save_animated_gif(
    frames: list[Image.Image], out_gif: Path, *, scale: int = 3, duration_ms: int = 400
) -> None:
    """Save a pixel-sharp animated GIF contact preview alongside `_preview_grid.png`."""
    if not frames:
        return
    scaled = [
        f.convert("P").resize((f.width * scale, f.height * scale), Image.Resampling.NEAREST)
        for f in frames
    ]
    scaled[0].save(
        out_gif,
        save_all=True,
        append_images=scaled[1:],
        duration=duration_ms,
        loop=0,
        optimize=False,
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Slice a raw ByteSloth sprite sheet into baseline-aligned 88x96 1-bit PNGs."
    )
    parser.add_argument("--input", required=True, help="Path to raw sprite sheet image.")
    parser.add_argument(
        "--outfit",
        required=True,
        help="Plugin/outfit identifier (default output: plugins/<outfit>/sprites).",
    )
    parser.add_argument(
        "--output-dir",
        default="",
        help="Explicit output directory (overrides plugins/<outfit>/sprites).",
    )
    parser.add_argument(
        "--names",
        default="",
        help="Comma-separated list of pose names in left-to-right, top-to-bottom order.",
    )
    parser.add_argument(
        "--emotion",
        default="",
        help="Target emotion name when slicing a multi-frame animation sheet with --frames.",
    )
    parser.add_argument(
        "--frames",
        action="store_true",
        help="Slice sheet as an animation sequence into <output-dir>/<emotion>/frame_0.png, frame_1.png, ... plus an animated .gif preview.",
    )
    parser.add_argument(
        "--expected-frames",
        type=int,
        default=0,
        help="Optional expected frame count when using --frames (0 = auto-detect all poses).",
    )
    parser.add_argument(
        "--merge-radius",
        type=int,
        default=15,
        help="Morphological dilation radius (px) to keep floating props grouped with poses.",
    )
    parser.add_argument(
        "--min-area",
        type=int,
        default=4000,
        help="Minimum bounding-box area (px^2) to keep (filters stray JPEG noise).",
    )
    parser.add_argument(
        "--mode",
        choices=("crisp", "dither"),
        default="crisp",
        help="1-bit quantization mode: 'crisp' (Otsu threshold) or 'dither' (Floyd-Steinberg).",
    )
    parser.add_argument("--canvas-width", type=int, default=DEFAULT_WIDTH)
    parser.add_argument("--canvas-height", type=int, default=DEFAULT_HEIGHT)
    parser.add_argument("--margin", type=int, default=DEFAULT_MARGIN)
    parser.add_argument(
        "--generate-sleep",
        action="store_true",
        help="Also generate a cohesive 1-bit sleep.png sprite in the output directory.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    input_path = Path(args.input)
    if not input_path.is_absolute():
        input_path = PROJECT_ROOT / input_path
    if not input_path.exists():
        raise FileNotFoundError(f"Input sprite sheet not found: {input_path}")

    out_dir = (
        Path(args.output_dir)
        if args.output_dir
        else PROJECT_ROOT / "plugins" / args.outfit / "sprites"
    )
    if not out_dir.is_absolute():
        out_dir = PROJECT_ROOT / out_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    gray = Image.open(input_path).convert("L")

    # Multi-frame animation sequence mode: --emotion <name> --frames
    if args.frames:
        if not args.emotion.strip():
            raise ValueError("--emotion <name> is required when using --frames.")
        emotion = args.emotion.strip()
        expected = args.expected_frames if args.expected_frames > 0 else None
        pose_crops = detect_pose_crops(
            gray,
            merge_radius=args.merge_radius,
            min_area=args.min_area,
            expected_count=expected,
        )
        if not pose_crops:
            raise RuntimeError("No animation frames detected in sprite sheet.")

        anim_dir = out_dir / emotion
        anim_dir.mkdir(parents=True, exist_ok=True)
        saved: list[tuple[str, Image.Image]] = []
        for idx, (box, crop) in enumerate(pose_crops):
            sprite = normalize_sprite(
                crop,
                width=args.canvas_width,
                height=args.canvas_height,
                margin=args.margin,
                mode=args.mode,
            )
            out_file = anim_dir / f"frame_{idx}.png"
            sprite.save(out_file, format="PNG", optimize=True)
            saved.append((f"frame_{idx}", sprite))
            print(
                f"  [OK] {_display_path(out_file)} "
                f"(src={box[2]-box[0]}x{box[3]-box[1]} -> {sprite.size[0]}x{sprite.size[1]} mode={sprite.mode} q={args.mode})"
            )

        preview_path = anim_dir / "_preview_grid.png"
        save_preview_grid(saved, preview_path, width=args.canvas_width, height=args.canvas_height)
        gif_path = anim_dir / f"_{emotion}_preview.gif"
        save_animated_gif([s for _, s in saved], gif_path)
        print(f"  [PREVIEW] {_display_path(preview_path)}")
        print(f"  [GIF]     {_display_path(gif_path)}")
        return

    # Standard multi-pose sheet mode: --names pose1,pose2,...
    names = [n.strip() for n in args.names.split(",") if n.strip()]
    if not names:
        raise ValueError("Provide either --names pose1,pose2,... OR --emotion <name> --frames.")

    pose_crops = detect_pose_crops(
        gray,
        merge_radius=args.merge_radius,
        min_area=args.min_area,
        expected_count=len(names),
    )

    if len(pose_crops) != len(names):
        raise RuntimeError(
            f"Detected {len(pose_crops)} pose(s) with --merge-radius={args.merge_radius}, "
            f"but {len(names)} name(s) were given ({names}). "
            f"Try adjusting --merge-radius (smaller if poses merged, larger if props split)."
        )

    saved = []
    for name, (box, crop) in zip(names, pose_crops):
        sprite = normalize_sprite(
            crop,
            width=args.canvas_width,
            height=args.canvas_height,
            margin=args.margin,
            mode=args.mode,
        )
        out_file = out_dir / f"{name}.png"
        sprite.save(out_file, format="PNG", optimize=True)
        saved.append((name, sprite))
        print(
            f"  [OK] {_display_path(out_file)} "
            f"(src={box[2]-box[0]}x{box[3]-box[1]} -> {sprite.size[0]}x{sprite.size[1]} mode={sprite.mode} q={args.mode})"
        )

    if args.generate_sleep:
        sleep_img = generate_sleep_sprite(
            width=args.canvas_width,
            height=args.canvas_height,
            margin=args.margin,
            mode=args.mode,
        )
        sleep_file = out_dir / "sleep.png"
        sleep_img.save(sleep_file, format="PNG", optimize=True)
        saved.append(("sleep", sleep_img))
        print(
            f"  [OK] {_display_path(sleep_file)} "
            f"(generated -> {sleep_img.size[0]}x{sleep_img.size[1]} mode={sleep_img.mode})"
        )

    preview_path = out_dir / "_preview_grid.png"
    save_preview_grid(saved, preview_path, width=args.canvas_width, height=args.canvas_height)
    print(f"  [PREVIEW] {_display_path(preview_path)}")


if __name__ == "__main__":
    main()
