#!/usr/bin/env python3
"""Generate lively 4-frame expressive 1-bit portrait animations (100x102) for ByteSloth v1.3.

Transforms each `plugins/<plugin>/sprites/<emotion>.png` (or `<emotion>/frame_0.png`) into
a crisp 4-frame loop:
    plugins/<plugin>/sprites/<emotion>/frame_0.png
    plugins/<plugin>/sprites/<emotion>/frame_1.png
    plugins/<plugin>/sprites/<emotion>/frame_2.png
    plugins/<plugin>/sprites/<emotion>/frame_3.png

Combines four pure 1-bit animation layers:
1. Expressive grounded breathing / nodding / bouncing / shivering + localized prop oscillation.
2. Natural eye blinking on open-eyed portraits (auto-detecting the exposed right eye).
3. Live AR visor HUD telemetry animations (equalizer bars, pulsing heart/alert, scanlines,
   loading/battery ticks, target glint).
4. Crisp 1-bit dynamic props & weather overlays (curling coffee steam, flickering menorah
   flames, falling rain/snow, floating musical notes, sweat drops, sparkles, drifting Zzz).

Also writes 2x/3x nearest-neighbor animated GIF previews into `./data/anim_previews/`.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

PROJECT_ROOT = Path(__file__).resolve().parent.parent
PLUGINS_DIR = PROJECT_ROOT / "plugins"
PREVIEW_DIR = PROJECT_ROOT / "data" / "anim_previews"
SPRITE_W = 100
SPRITE_H = 102
NUM_FRAMES = 4


def _to_ink_mask(img: Image.Image) -> np.ndarray:
    return np.asarray(img.convert("1"), dtype=np.uint8) == 0


def _mask_to_1bit(mask: np.ndarray) -> Image.Image:
    out = np.where(mask, 0, 255).astype(np.uint8)
    return Image.fromarray(out, mode="L").point(lambda p: 255 if p > 128 else 0, mode="1")


def _shift_mask(mask: np.ndarray, dx: int, dy: int) -> np.ndarray:
    h, w = mask.shape
    out = np.zeros_like(mask)
    sy0, sy1 = max(0, -dy), min(h, h - dy)
    sx0, sx1 = max(0, -dx), min(w, w - dx)
    dy0 = max(0, dy)
    dx0 = max(0, dx)
    if sy1 > sy0 and sx1 > sx0:
        out[dy0 : dy0 + (sy1 - sy0), dx0 : dx0 + (sx1 - sx0)] = mask[sy0:sy1, sx0:sx1]
    return out


def _find_ink_bounds(mask: np.ndarray) -> tuple[int, int, int, int]:
    ys = np.where(mask.any(axis=1))[0]
    xs = np.where(mask.any(axis=0))[0]
    if len(ys) == 0 or len(xs) == 0:
        return (8, 8, SPRITE_W - 8, SPRITE_H - 8)
    return (int(xs[0]), int(ys[0]), int(xs[-1]), int(ys[-1]))


def _grounded_breathe(
    mask: np.ndarray, lift_px: int, sway_x: int = 0, split_ratio: float = 0.74
) -> np.ndarray:
    """Lift/sway upper portrait smoothly while keeping the lower bust/desk baseline anchored."""
    if lift_px == 0 and sway_x == 0:
        return mask.copy()
    h, w = mask.shape
    _, y_top, _, y_bot = _find_ink_bounds(mask)
    split_y = max(12, min(h - 6, y_top + int((y_bot - y_top) * split_ratio)))

    out = np.zeros_like(mask)
    out[split_y:, :] = mask[split_y:, :]

    upper = np.zeros_like(mask)
    upper[:split_y, :] = mask[:split_y, :]
    shifted = _shift_mask(upper, dx=sway_x, dy=-lift_px)
    out |= shifted

    # Seam bridge so hoodie/shoulder outlines never split open on a 2-3px lift
    if lift_px > 0:
        seam_row = mask[min(split_y, h - 1), :]
        for fy in range(max(0, split_y - lift_px), split_y):
            out[fy, :] |= seam_row
    return out


def _oscillate_region(
    mask: np.ndarray, x0: int, y0: int, x1: int, y1: int, dx: int, dy: int
) -> np.ndarray:
    """Subtly shift a localized hand/prop sub-region (e.g., flag, mug, keyboard, turntable)."""
    if dx == 0 and dy == 0:
        return mask
    h, w = mask.shape
    x0, x1 = max(0, x0), min(w, x1)
    y0, y1 = max(0, y0), min(h, y1)
    if x1 <= x0 + 4 or y1 <= y0 + 4:
        return mask

    out = mask.copy()
    patch = np.zeros_like(mask)
    patch[y0:y1, x0:x1] = mask[y0:y1, x0:x1]
    out[y0:y1, x0:x1] = False
    out |= _shift_mask(patch, dx=dx, dy=dy)
    return out


def _apply_eye_blink(img: Image.Image, ink_mask: np.ndarray, frame_idx: int) -> None:
    """Detect exposed open right eye (white sclera inside dark eye patch) and blink on frame 2."""
    if frame_idx != 2:
        return
    x0, y0, x1, y1 = _find_ink_bounds(ink_mask)
    bw, bh = x1 - x0, y1 - y0
    # Search right-eye dark patch area of the close-up portrait
    ex0 = x0 + int(bw * 0.50)
    ex1 = x0 + int(bw * 0.78)
    ey0 = y0 + int(bh * 0.28)
    ey1 = y0 + int(bh * 0.56)

    sub = ink_mask[ey0:ey1, ex0:ex1]
    if sub.size == 0:
        return

    # Find compact white sclera pixels (False in ink_mask) surrounded by black eye-patch ink
    white = ~sub
    sh, sw = white.shape
    best_cluster: list[tuple[int, int]] = []
    visited = np.zeros_like(white)

    for ry in range(1, sh - 1):
        for rx in range(1, sw - 1):
            if not white[ry, rx] or visited[ry, rx]:
                continue
            stack = [(ry, rx)]
            visited[ry, rx] = True
            cluster: list[tuple[int, int]] = []
            touches_border = False
            while stack:
                cy, cx = stack.pop()
                cluster.append((cy, cx))
                if cy == 0 or cy == sh - 1 or cx == 0 or cx == sw - 1:
                    touches_border = True
                for ny, nx in ((cy - 1, cx), (cy + 1, cx), (cy, cx - 1), (cy, cx + 1)):
                    if 0 <= ny < sh and 0 <= nx < sw and white[ny, nx] and not visited[ny, nx]:
                        visited[ny, nx] = True
                        stack.append((ny, nx))
            # Open eye sclera is a closed white ring/blob of 6..55 pixels fully enclosed in the black patch
            if not touches_border and 6 <= len(cluster) <= 55 and len(cluster) > len(best_cluster):
                best_cluster = cluster

    if not best_cluster:
        return

    ys = [p[0] for p in best_cluster]
    xs = [p[1] for p in best_cluster]
    cy_mid = ey0 + (min(ys) + max(ys)) // 2
    gx0, gx1 = ex0 + min(xs), ex0 + max(xs)

    d = ImageDraw.Draw(img)
    # Close the open eye into a crisp dark eyelid with a subtle 1px curved blink glint
    for ry, rx in best_cluster:
        d.point((ex0 + rx, ey0 + ry), fill=0)
    if gx1 - gx0 >= 3:
        d.line([(gx0 + 1, cy_mid), (gx1 - 1, cy_mid)], fill=1, width=1)


def _find_visor_lens(ink_mask: np.ndarray) -> tuple[int, int, int, int] | None:
    """Locate the dark interior lens rectangle of the left-eye AR visor."""
    x0, y0, x1, y1 = _find_ink_bounds(ink_mask)
    bw, bh = x1 - x0, y1 - y0
    vx0 = x0 + int(bw * 0.16)
    vx1 = x0 + int(bw * 0.52)
    vy0 = y0 + int(bh * 0.26)
    vy1 = y0 + int(bh * 0.56)

    sub = ink_mask[vy0:vy1, vx0:vx1]
    if sub.size == 0 or sub.sum() < 40:
        return None

    # Find densest 11x7 dark visor interior block
    best_score = 0
    best_box: tuple[int, int, int, int] | None = None
    win_h, win_w = 7, 11
    sh, sw = sub.shape
    for ry in range(0, max(1, sh - win_h)):
        for rx in range(0, max(1, sw - win_w)):
            score = int(sub[ry : ry + win_h, rx : rx + win_w].sum())
            if score > best_score:
                best_score = score
                best_box = (vx0 + rx, vy0 + ry, vx0 + rx + win_w - 1, vy0 + ry + win_h - 1)

    if best_box is None or best_score < 42:
        return None
    return best_box


def _animate_visor_hud(
    img: Image.Image, ink_mask: np.ndarray, emotion: str, frame_idx: int
) -> None:
    """Animate crisp 1-bit pixel HUD telemetry inside the character's AR visor lens."""
    if frame_idx == 0:
        return
    lens = _find_visor_lens(ink_mask)
    if lens is None:
        return
    lx0, ly0, lx1, ly1 = lens
    cx = (lx0 + lx1) // 2
    cy = (ly0 + ly1) // 2
    em = emotion.lower()
    d = ImageDraw.Draw(img)

    # Skip sunglasses poses without an AR visor screen
    if em in ("summer_chill", "weekend_chill"):
        return

    if any(k in em for k in ("vibing", "dj_scratch", "tgif")):
        # Dancing 4-bar audio equalizer inside visor
        d.rectangle([lx0 + 1, ly0 + 1, lx1 - 1, ly1 - 1], fill=0)
        heights = [
            (2, 4, 3, 5),
            (4, 2, 5, 3),
            (3, 5, 2, 4),
        ][frame_idx - 1]
        for i, h_bar in enumerate(heights):
            bx = lx0 + 2 + i * 2
            if bx < lx1:
                d.line([(bx, ly1 - 1), (bx, max(ly0 + 1, ly1 - h_bar))], fill=1, width=1)

    elif any(k in em for k in ("alert", "fixing", "shocked", "panic", "summer_melting", "cpu_overload", "overheat")):
        # Flashing warning scanline / exclamation blink
        if frame_idx in (1, 3):
            d.rectangle([lx0 + 1, ly0 + 1, lx1 - 1, ly1 - 1], fill=0)
            d.line([(cx, ly0 + 1), (cx, ly1 - 3)], fill=1, width=1)
            d.point((cx, ly1 - 1), fill=1)
        else:
            d.line([(lx0 + 2, cy), (lx1 - 2, cy)], fill=1, width=1)

    elif em == "offline":
        # Blinking disconnected "X" inside visor
        if frame_idx in (1, 3):
            d.rectangle([lx0 + 1, ly0 + 1, lx1 - 1, ly1 - 1], fill=0)
            d.line([(cx - 2, cy - 2), (cx + 2, cy + 2)], fill=1, width=1)
            d.line([(cx - 2, cy + 2), (cx + 2, cy - 2)], fill=1, width=1)

    elif em == "facepalm":
        # Animated three-dot "..." loading ellipsis inside visor
        d.rectangle([lx0 + 1, ly0 + 1, lx1 - 1, ly1 - 1], fill=0)
        for dot_i in range(frame_idx):
            dx_dot = lx0 + 2 + dot_i * 3
            if dx_dot < lx1 - 1:
                d.rectangle([dx_dot, cy, dx_dot + 1, cy + 1], fill=1)

    elif em == "coding":
        # Animated terminal cursor / code tick inside visor
        if frame_idx in (1, 3):
            d.rectangle([lx1 - 3, cy - 1, lx1 - 2, cy + 1], fill=1)
        else:
            d.line([(lx0 + 2, cy), (lx0 + 5, cy)], fill=1, width=1)

    elif em == "idea":
        # Bright pulsing eureka burst inside visor
        if frame_idx in (1, 3):
            d.rectangle([lx0 + 1, ly0 + 1, lx1 - 1, ly1 - 1], fill=0)
            d.line([(cx - 2, cy), (cx + 2, cy)], fill=1, width=1)
            d.line([(cx, cy - 2), (cx, cy + 2)], fill=1, width=1)

    elif any(k in em for k in ("nervous", "wife_birthday", "fika_eating")):
        # Pulsing pixel heart <3 inside visor
        if frame_idx == 2:
            d.rectangle([lx0 + 1, ly0 + 1, lx1 - 1, ly1 - 1], fill=0)
            pts = [
                (cx - 2, cy - 1), (cx - 1, cy - 2), (cx, cy - 1),
                (cx + 1, cy - 2), (cx + 2, cy - 1),
                (cx - 2, cy), (cx - 1, cy), (cx, cy), (cx + 1, cy), (cx + 2, cy),
                (cx - 1, cy + 1), (cx, cy + 1), (cx + 1, cy + 1),
                (cx, cy + 2),
            ]
            d.point(pts, fill=1)
        elif frame_idx == 3:
            d.point([(lx0 + 2, ly0 + 1), (lx1 - 2, ly0 + 1)], fill=1)

    elif em in ("low_battery", "low_memory"):
        # Blinking low-battery / low-RAM warning bar
        if frame_idx in (1, 3):
            d.rectangle([lx0 + 1, ly0 + 1, lx1 - 1, ly1 - 1], fill=0)
            d.rectangle([lx0 + 2, cy - 1, lx0 + 3, cy + 1], fill=1)

    elif em == "sleep":
        # Gentle slow standby pulse bar
        if frame_idx == 2:
            d.line([(lx0 + 2, cy), (lx1 - 2, cy)], fill=1, width=1)

    else:
        # Subtle moving AR HUD scanline / status pixel sweep across visor
        scan_x = lx0 + 2 + ((frame_idx * 3) % max(3, (lx1 - lx0 - 3)))
        d.line([(scan_x, ly0 + 1), (scan_x, ly1 - 1)], fill=1, width=1)


def _draw_sparkle(d: ImageDraw.ImageDraw, cx: int, cy: int, size: int = 2) -> None:
    d.line([(cx - size, cy), (cx + size, cy)], fill=0, width=1)
    d.line([(cx, cy - size), (cx, cy + size)], fill=0, width=1)


def _draw_note(d: ImageDraw.ImageDraw, x: int, y: int) -> None:
    d.rectangle([x, y + 3, x + 2, y + 5], fill=0)
    d.line([(x + 2, y + 4), (x + 2, y)], fill=0, width=1)
    d.line([(x + 2, y), (x + 5, y + 1)], fill=0, width=1)


def _draw_mini_z(d: ImageDraw.ImageDraw, x: int, y: int, sz: int = 4) -> None:
    d.line([(x, y), (x + sz, y)], fill=0, width=1)
    d.line([(x + sz, y), (x, y + sz)], fill=0, width=1)
    d.line([(x, y + sz), (x + sz, y + sz)], fill=0, width=1)


def _draw_steam(d: ImageDraw.ImageDraw, x: int, y: int, phase: int) -> None:
    dx = 1 if phase % 2 == 1 else -1
    d.line([(x, y), (x + dx, y - 3), (x, y - 6), (x - dx, y - 9)], fill=0, width=1)


def synthesize_4_frames(plugin_id: str, emotion: str, base_img: Image.Image) -> list[Image.Image]:
    """Generate a lively 4-frame 1-bit animation sequence `[frame_0..frame_3]`."""
    base_1bit = base_img.convert("1")
    if base_1bit.size != (SPRITE_W, SPRITE_H):
        base_1bit = base_1bit.resize((SPRITE_W, SPRITE_H), Image.Resampling.NEAREST)

    mask0 = _to_ink_mask(base_1bit)
    em = emotion.lower()
    frames: list[Image.Image] = [base_1bit.copy()]

    for f in (1, 2, 3):
        # 1. Expressive Body/Head Motion + Localized Prop Oscillation
        if em == "sleep":
            m = _grounded_breathe(mask0, lift_px=(0, 1, 2, 1)[f], split_ratio=0.78)

        elif em == "firing":
            # Crisp rifle recoil kickback on frame 1 -> recover -> steady
            dx = (0, -3, -1, 0)[f]
            dy = (0, -1, 0, 0)[f]
            m = _shift_mask(mask0, dx=dx, dy=dy)

        elif any(k in em for k in ("nervous", "winter_blues", "rain_drenched", "alert", "shocked", "panic", "cpu_overload")):
            # Rapid shivering / anxious tremble
            dx = (0, -2, 2, -1)[f]
            dy = (0, -1, 0, -1)[f]
            m = _grounded_breathe(mask0, lift_px=abs(dy), sway_x=dx, split_ratio=0.76)

        elif em == "offline":
            # Confused gentle sway + lifting unplugged cord slightly
            m = _grounded_breathe(mask0, lift_px=(0, 1, 2, 1)[f], sway_x=(0, -1, 0, 1)[f], split_ratio=0.76)
            m = _oscillate_region(m, 76, 40, 99, 98, dx=0, dy=(0, -2, -1, 0)[f])

        elif em in ("fixing", "coding"):
            # Focused / frantic leaning & mechanical keyboard typing motion
            lift = (0, 2, 1, 2)[f] if em == "fixing" else (0, 1, 2, 1)[f]
            sway = (0, -1, 1, 0)[f] if em == "fixing" else (0, 0, 1, 0)[f]
            m = _grounded_breathe(mask0, lift_px=lift, sway_x=sway, split_ratio=0.70)
            m = _oscillate_region(m, 34, 74, 98, 100, dx=(0, 1, -1, 1)[f], dy=(0, -1, 0, -1)[f])

        elif em == "dj_scratch":
            # Head nod + rhythmic vinyl scratching motion on bottom turntable
            m = _grounded_breathe(mask0, lift_px=(0, 2, 0, 2)[f], sway_x=(0, 1, 0, -1)[f], split_ratio=0.66)
            m = _oscillate_region(m, 20, 72, 92, 100, dx=(0, 2, 0, -2)[f], dy=0)

        elif any(k in em for k in ("vibing", "tgif", "celebrat", "victory", "resolved", "birthday_party", "thumbs_up", "idea")):
            # Lively upbeat 2-3px bounce/nod
            lift = (0, 2, 3, 1)[f]
            sway = (0, 1, 0, -1)[f]
            m = _grounded_breathe(mask0, lift_px=lift, sway_x=sway, split_ratio=0.78)
            # Subtle waving hand/flag/bulb motion on upper-right side
            if em in ("celebrating", "tgif_party", "resolved", "idea"):
                m = _oscillate_region(m, 64, 6, 98, 56, dx=(0, 1, 0, -1)[f], dy=(0, -1, -2, -1)[f])

        elif any(k in em for k in ("trophy", "new_year_santa", "shabbat_kiddush", "fika_cozy", "coffee", "monitoring", "birthday_cake")):
            # Warm breathing nod + subtle cup/trophy/hand raise
            m = _grounded_breathe(mask0, lift_px=(0, 1, 2, 1)[f], split_ratio=0.74)
            m = _oscillate_region(m, 54, 40, 96, 94, dx=0, dy=(0, -1, -2, -1)[f])

        elif any(k in em for k in ("summer_melting", "exhausted", "overheat")):
            # Heavy panting / feverish torso heave + fan wave on summer_melting
            m = _grounded_breathe(mask0, lift_px=(0, 2, 3, 1)[f], split_ratio=0.68)
            if em == "summer_melting":
                m = _oscillate_region(m, 54, 42, 96, 92, dx=(0, 2, -1, 1)[f], dy=(0, -1, 1, 0)[f])

        elif em == "hanukkah_dreidel":
            # Playful bounce + subtle dreidel spin wobble on lower-right
            m = _grounded_breathe(mask0, lift_px=(0, 1, 2, 1)[f], split_ratio=0.74)
            m = _oscillate_region(m, 56, 56, 96, 98, dx=(0, 1, -1, 1)[f], dy=0)

        else:
            # Natural smooth 4-step breathing & subtle head sway
            m = _grounded_breathe(mask0, lift_px=(0, 1, 2, 1)[f], sway_x=(0, 0, 1, 0)[f], split_ratio=0.74)

        frame_img = _mask_to_1bit(m)

        # 2. Natural Eye Blink on Frame 2 (auto-detects open right eye)
        _apply_eye_blink(frame_img, m, f)

        # 3. Live AR Visor HUD Telemetry
        _animate_visor_hud(frame_img, m, em, f)

        # 4. Crisp 1-Bit Dynamic Prop & Weather Overlays
        d = ImageDraw.Draw(frame_img)

        if em == "sleep":
            # Gentle drifting Z and twinkling stars in clear upper-left sky
            zx = 22 + f * 3
            zy = 22 - f * 3
            _draw_mini_z(d, zx, zy, sz=4 if f % 2 == 1 else 5)
            _draw_sparkle(d, (0, 12, 18, 10)[f], (0, 14, 10, 22)[f], size=2)

        elif em in ("fika_cozy", "coffee", "monitoring", "bored"):
            # Rising curling coffee steam wisps in clear space above mug / corner
            sx = 44 if em == "fika_cozy" else (78 if em == "coffee" else (82 if em == "monitoring" else 86))
            sy = 64 if em == "fika_cozy" else (46 if em == "coffee" else (50 if em == "monitoring" else 24))
            _draw_steam(d, sx, sy - f * 2, phase=f)
            if em == "coffee":
                _draw_steam(d, sx + 8, sy - 4 - f * 2, phase=f + 1)
            if f in (1, 3):
                _draw_sparkle(d, 10, 12, size=1)

        elif em == "coding":
            # Floating mini terminal ticks / keystroke sparks in upper-right
            if f % 2 == 1:
                d.line([(82, 12), (88, 12)], fill=0, width=1)
                d.line([(82, 16), (86, 16)], fill=0, width=1)
            else:
                d.line([(82, 12), (90, 12)], fill=0, width=1)
                d.line([(82, 16), (89, 16)], fill=0, width=1)
            _draw_sparkle(d, 10, 14 + (f % 2) * 3, size=1)

        elif em == "idea":
            # Extra radiant sparkles pulsing around the lightbulb
            _draw_sparkle(d, (0, 62, 92, 66)[f], (0, 10, 10, 16)[f], size=2)
            _draw_sparkle(d, (0, 10, 14, 10)[f], (0, 16, 12, 20)[f], size=2 if f % 2 == 1 else 1)

        elif em == "fika_eating":
            # Happy floating sparkles & crumb puff
            _draw_sparkle(d, (0, 10, 14, 8)[f], (0, 16, 10, 20)[f], size=2)
            _draw_sparkle(d, (0, 88, 84, 90)[f], (0, 14, 18, 12)[f], size=2)

        elif em == "hanukkah_menorah":
            # Flickering flames above right-side menorah candles + starlight
            for idx, fx in enumerate((62, 68, 74, 80, 86, 91)):
                fy = 44 - ((idx + f) % 2)
                if (idx + f) % 2 == 0:
                    d.point([(fx, fy), (fx, fy - 1)], fill=0)
            _draw_sparkle(d, (0, 10, 14, 10)[f], (0, 14, 10, 18)[f], size=2)

        elif em == "hanukkah_dreidel":
            # Spin motion arcs around dreidel + festive twinkle
            if f % 2 == 1:
                d.line([(62, 88), (67, 92)], fill=0, width=1)
                d.line([(89, 84), (93, 88)], fill=0, width=1)
            _draw_sparkle(d, (0, 12, 86, 14)[f], 12, size=2)

        elif "rain" in em:
            # Diagonal falling rain streaks advancing cleanly across all 4 frames
            for col in range(5):
                rx = 8 + col * 21 + (f * 2)
                ry = 4 + ((col * 17 + f * 15) % 74)
                if rx < SPRITE_W - 2 and ry < SPRITE_H - 8:
                    d.line([(rx, ry), (rx - 2, ry + 5)], fill=0, width=1)

        elif em in ("winter_blues", "new_year_santa", "shooting", "firing", "victory"):
            # Drifting snowflakes + muzzle puff / wind lines
            for i in range(4):
                sx = (8 + i * 24 - f * 5) % (SPRITE_W - 4)
                sy = 5 + ((i * 19 + f * 10) % 52)
                _draw_sparkle(d, sx, sy, size=1)
            if em == "firing" and f == 1:
                _draw_sparkle(d, 93, 46, size=3)

        elif any(k in em for k in ("vibing", "dj_scratch", "tgif", "weekend_chill")):
            # Bobbing musical notes in clean upper corners around headphones
            ny1 = 5 + (0, -2, 0, 2)[f]
            ny2 = 5 + (0, 2, -1, -2)[f]
            if em in ("dj_scratch", "weekend_chill"):
                _draw_note(d, 8 + (f % 2), ny1)
                _draw_note(d, 86 - (f % 2), ny2)
            else:
                _draw_sparkle(d, 16 + (f % 3), ny1 + 2, size=2 if f % 2 == 1 else 1)
                _draw_sparkle(d, 82 - (f % 3), ny2 + 2, size=1 if f % 2 == 1 else 2)

        elif em in ("alert", "fixing", "shocked", "panic", "cpu_overload"):
            # Pulsing alarm ticks & panic sweat/impact sparks
            if f % 2 == 1:
                d.line([(6, 12), (12, 18)], fill=0, width=1)
                d.line([(92, 12), (86, 18)], fill=0, width=1)
            else:
                d.line([(4, 16), (10, 20)], fill=0, width=1)
                d.line([(94, 16), (88, 20)], fill=0, width=1)
            if em in ("fixing", "panic", "cpu_overload"):
                d.rectangle([8, 28 + f * 6, 9, 30 + f * 6], fill=0)

        elif em in ("summer_melting", "exhausted", "nervous", "overheat"):
            # Rising heat/breath steam + falling sweat drop
            _draw_steam(d, 90, 26 - f * 2, phase=f)
            sw_y = 22 + f * 8
            d.rectangle([8, sw_y, 9, sw_y + 2], fill=0)

        elif em in ("defeat", "facepalm", "low_battery", "low_memory"):
            # Slow sigh wisp / glitch pixel / teardrop
            if f in (2, 3):
                _draw_steam(d, 88, 26 - f * 2, phase=f)
            d.rectangle([10, 32 + f * 6, 11, 34 + f * 6], fill=0)

        elif em == "offline":
            # Blinking disconnected signal ticks in upper-left corner
            if f in (1, 3):
                d.line([(8, 12), (14, 18)], fill=0, width=1)
                d.line([(14, 12), (8, 18)], fill=0, width=1)
            else:
                d.rectangle([10, 14, 12, 16], fill=0)

        else:
            # Celebrations, trophy, wife_birthday, resolved, chill, passover, shabbat, smug, thumbs_up
            p1 = ((8, 12), (12, 8), (8, 16), (14, 12))[f]
            p2 = ((90, 14), (86, 10), (92, 18), (88, 12))[f]
            _draw_sparkle(d, p1[0], p1[1], size=2 if f % 2 == 1 else 1)
            _draw_sparkle(d, p2[0], p2[1], size=1 if f % 2 == 1 else 2)

        frames.append(frame_img)

    return frames


def save_gif_preview(
    frames: list[Image.Image], out_gif: Path, scale: int = 2, duration_ms: int = 330
) -> None:
    out_gif.parent.mkdir(parents=True, exist_ok=True)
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


def process_all_plugins() -> None:
    PREVIEW_DIR.mkdir(parents=True, exist_ok=True)
    # Remove stale preview gifs from older sprite sets
    for old_gif in PREVIEW_DIR.glob("*.gif"):
        old_gif.unlink()

    total_emotions = 0

    for plugin_dir in sorted(PLUGINS_DIR.iterdir()):
        sprites_dir = plugin_dir / "sprites"
        if not plugin_dir.is_dir() or not sprites_dir.exists():
            continue

        plugin_id = plugin_dir.name
        emotion_sources: dict[str, Path] = {}
        for png in sorted(sprites_dir.glob("*.png")):
            if png.name.startswith("_"):
                continue
            emotion_sources[png.stem] = png
        for sub in sorted(sprites_dir.iterdir()):
            if sub.is_dir() and not sub.name.startswith("_"):
                f0 = sub / "frame_0.png"
                if f0.exists() and sub.name not in emotion_sources:
                    emotion_sources[sub.name] = f0

        plugin_grid_frames: list[list[tuple[str, Image.Image]]] = [[] for _ in range(NUM_FRAMES)]

        for emotion, src_path in sorted(emotion_sources.items()):
            with Image.open(src_path) as raw_img:
                frames = synthesize_4_frames(plugin_id, emotion, raw_img)

            anim_dir = sprites_dir / emotion
            anim_dir.mkdir(parents=True, exist_ok=True)
            for idx, frame in enumerate(frames):
                frame.save(anim_dir / f"frame_{idx}.png", format="PNG", optimize=True)
                plugin_grid_frames[idx].append((emotion, frame))

            if src_path.parent == sprites_dir:
                src_path.unlink()

            gif_path = PREVIEW_DIR / f"{plugin_id}__{emotion}.gif"
            save_gif_preview(frames, gif_path, scale=3, duration_ms=330)
            total_emotions += 1
            print(
                f"  [ANIM] {plugin_id}/{emotion}: 4 frames (100x102) -> "
                f"{anim_dir.relative_to(PROJECT_ROOT)}/frame_0..3.png"
            )

        if plugin_grid_frames[0]:
            cols = min(4, len(plugin_grid_frames[0]))
            rows = (len(plugin_grid_frames[0]) + cols - 1) // cols
            cell_w, cell_h = SPRITE_W + 14, SPRITE_H + 18
            composite_frames: list[Image.Image] = []
            for f_idx in range(NUM_FRAMES):
                sheet = Image.new("L", (cols * cell_w + 8, rows * cell_h + 8), 215)
                d = ImageDraw.Draw(sheet)
                for i, (label, spr) in enumerate(plugin_grid_frames[f_idx]):
                    r, c = divmod(i, cols)
                    x0, y0 = 4 + c * cell_w, 4 + r * cell_h
                    sheet.paste(spr.convert("L"), (x0 + 7, y0 + 2))
                    d.text((x0 + 4, y0 + SPRITE_H + 4), label[:16], fill=0)
                composite_frames.append(sheet)
            save_gif_preview(
                composite_frames,
                PREVIEW_DIR / f"_plugin_{plugin_id}.gif",
                scale=2,
                duration_ms=330,
            )

    print(
        f"\nGenerated 4-frame 1-bit animations ({total_emotions * NUM_FRAMES} frames) "
        f"for {total_emotions} emotion(s)."
    )
    print(f"Animated GIF previews written to: {PREVIEW_DIR.relative_to(PROJECT_ROOT)}/")


if __name__ == "__main__":
    process_all_plugins()
