"""1-bit (250x122) e-ink frame renderer: 100x102 close-up portrait (left) + 142x102 caption (right)."""

from __future__ import annotations

import logging
import re
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

from app.core.plugin_manager import PluginManager, ResolvedContext
from app.models import ActiveFrameState, sanitize_caption

logger = logging.getLogger(__name__)

CANVAS_WIDTH = 250
CANVAS_HEIGHT = 122
HEADER_HEIGHT = 14
PORTRAIT_WIDTH = 100
PORTRAIT_HEIGHT = 102

DEFAULT_FONT_CANDIDATES: list[str] = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    "/System/Library/Fonts/Supplemental/Verdana.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/System/Library/Fonts/Menlo.ttc",
]

BOLD_FONT_CANDIDATES: list[str] = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
    "/System/Library/Fonts/Supplemental/Verdana Bold.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/System/Library/Fonts/Menlo.ttc",
]


def _load_font(
    size: int, bold: bool = False, custom_path: str = ""
) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates: list[str] = []
    if custom_path:
        candidates.append(custom_path)
    candidates.extend(BOLD_FONT_CANDIDATES if bold else DEFAULT_FONT_CANDIDATES)
    for path_str in candidates:
        p = Path(path_str)
        if p.exists():
            try:
                return ImageFont.truetype(str(p), size=size)
            except Exception:
                continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _wrap_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    max_width: int,
) -> list[str]:
    words = text.split()
    if not words:
        return [""]

    lines: list[str] = []
    current = ""
    for word in words:
        candidate = f"{current} {word}".strip() if current else word
        if draw.textlength(candidate, font=font) <= max_width:
            current = candidate
            continue
        if current:
            lines.append(current)
            current = ""
        if draw.textlength(word, font=font) <= max_width:
            current = word
        else:
            chunk = ""
            for ch in word:
                if draw.textlength(chunk + ch, font=font) <= max_width:
                    chunk += ch
                else:
                    if chunk:
                        lines.append(chunk)
                    chunk = ch
            current = chunk

    if current:
        lines.append(current)
    return lines


class FrameRenderer:
    """Renders crisp 250x122 1-bit monochrome frames with multi-frame 88x96 sprites."""

    def __init__(self, plugin_manager: PluginManager, custom_font_path: str = "") -> None:
        self.plugin_manager = plugin_manager
        self._frames_cache: dict[tuple[str, str, tuple[float, ...]], list[Image.Image]] = {}
        self._status_font = _load_font(10, bold=True, custom_path=custom_font_path)
        self._badge_font = _load_font(10, bold=True, custom_path=custom_font_path)
        self._info_fonts = [
            _load_font(sz, bold=True, custom_path=custom_font_path) for sz in (10, 9)
        ]
        self._caption_fonts = [
            _load_font(sz, bold=False, custom_path=custom_font_path) for sz in (13, 12, 11, 10)
        ]

    def clear_cache(self) -> None:
        self._frames_cache.clear()

    def get_frame_count(self, plugin_id: str, emotion: str) -> int:
        return max(1, len(self.plugin_manager.sprite_frames(plugin_id, emotion)))

    def _get_sprite_frames(self, plugin_id: str, emotion: str) -> list[Image.Image]:
        pid, em = self.plugin_manager.coerce_sprite(plugin_id, emotion)
        paths = self.plugin_manager.sprite_frames(pid, em)
        mtimes = tuple(p.stat().st_mtime if p.exists() else 0.0 for p in paths)
        cache_key = (pid, em, mtimes)

        if cache_key not in self._frames_cache:
            loaded: list[Image.Image] = []
            for p in paths:
                if p.exists():
                    with Image.open(p) as img:
                        loaded.append(img.convert("1").copy())
            if not loaded:
                loaded.append(Image.new("1", (PORTRAIT_WIDTH, PORTRAIT_HEIGHT), 1))
            self._frames_cache[cache_key] = loaded
        return self._frames_cache[cache_key]

    @staticmethod
    def _draw_wifi_icon(draw: ImageDraw.ImageDraw, x: int, y: int, *, online: bool) -> None:
        """Draw a crisp 9x8 1-bit network glyph (white on black header bar)."""
        if online:
            # Outer Wi-Fi arc
            draw.line([(x + 2, y), (x + 6, y)], fill=1, width=1)
            draw.point([(x + 1, y + 1), (x + 7, y + 1)], fill=1)
            draw.point([(x, y + 2), (x + 8, y + 2)], fill=1)
            # Middle Wi-Fi arc
            draw.line([(x + 3, y + 3), (x + 5, y + 3)], fill=1, width=1)
            draw.point([(x + 2, y + 4), (x + 6, y + 4)], fill=1)
            # Center signal dot
            draw.rectangle([x + 4, y + 6, x + 4, y + 7], fill=1)
        else:
            # Crisp 7x7 disconnected X glyph
            draw.line([(x + 1, y + 1), (x + 7, y + 7)], fill=1, width=1)
            draw.line([(x + 7, y + 1), (x + 1, y + 7)], fill=1, width=1)

    @staticmethod
    def _draw_battery_icon(
        draw: ImageDraw.ImageDraw,
        x: int,
        y: int,
        *,
        battery_pct: int | None,
        undervoltage: bool,
        tick: int,
    ) -> None:
        """Draw a crisp 15x8 1-bit battery/power glyph (white on black header bar)."""
        # Outer battery body (13x8) + right terminal nub (2x4)
        draw.rectangle([x, y, x + 12, y + 7], fill=0, outline=1)
        draw.rectangle([x + 13, y + 2, x + 14, y + 5], fill=1)

        if undervoltage:
            # Flashing exclamation mark when Raspberry Pi reports undervoltage
            if tick % 2 == 0:
                draw.line([(x + 6, y + 2), (x + 6, y + 4)], fill=1, width=1)
                draw.point([(x + 6, y + 6)], fill=1)
            return

        if battery_pct is not None:
            pct = max(0, min(100, int(round(float(battery_pct)))))
            fill_w = int(round((pct / 100.0) * 9))
            if fill_w > 0:
                draw.rectangle([x + 2, y + 2, x + 1 + fill_w, y + 5], fill=1)
            return

        # USB wall-powered (no hardware battery sensor): crisp charging bolt inside casing
        bolt_pixels = [
            (x + 7, y + 1),
            (x + 6, y + 2),
            (x + 5, y + 3),
            (x + 6, y + 3),
            (x + 7, y + 3),
            (x + 6, y + 4),
            (x + 5, y + 5),
            (x + 4, y + 6),
        ]
        draw.point(bolt_pixels, fill=1)

    def _draw_status_bar(
        self, draw: ImageDraw.ImageDraw, ctx: ResolvedContext, badge_text: str, tick: int
    ) -> None:
        del badge_text  # Top-right plugin/badge pill removed for a cleaner e-ink status bar
        draw.rectangle([0, 0, CANVAS_WIDTH - 1, HEADER_HEIGHT - 1], fill=0)

        # Blinking live pixel + compact HH:MM and short date on the left
        if tick % 2 == 0:
            draw.rectangle([3, 6, 4, 7], fill=1)
        time_display = ctx.local_time_str
        if tick % 2 == 1 and ":" in time_display:
            time_display = time_display.replace(":", " ", 1)

        left_text = f"{time_display} {ctx.local_date_str}"
        bbox = draw.textbbox((0, 0), "23:45", font=self._status_font)
        text_h = bbox[3] - bbox[1]
        text_y = max(0, (HEADER_HEIGHT - text_h) // 2) - bbox[1]
        draw.text((8, text_y), left_text, fill=1, font=self._status_font)
        left_end_x = 8 + int(draw.textlength(left_text, font=self._status_font))

        amb = ctx.ambient_data or {}
        # Right cluster: [Temp °C] --12px-- [WiFi 9x8] --7px-- [Battery/Power 15x8]
        bat_x = CANVAS_WIDTH - 18  # 232..246
        wifi_x = bat_x - 16  # 216..224 (7px clear gap before battery)
        icon_y = 3  # centered inside 14px bar (y=3..10)

        self._draw_battery_icon(
            draw,
            bat_x,
            icon_y,
            battery_pct=amb.get("battery_pct"),
            undervoltage=bool(amb.get("undervoltage", False)),
            tick=tick,
        )
        self._draw_wifi_icon(
            draw,
            wifi_x,
            icon_y,
            online=(amb.get("online") is not False),
        )

        temp_c = amb.get("temperature_c")
        num_part = f"{round(float(temp_c))}" if temp_c is not None else "--"
        num_w = int(draw.textlength(num_part, font=self._status_font))
        c_w = int(draw.textlength("C", font=self._status_font))
        deg_w = 3  # crisp 3x3 pixel hollow degree ring
        total_temp_w = num_w + 1 + deg_w + 1 + c_w
        temp_x = wifi_x - total_temp_w - 12
        if temp_x > left_end_x + 6:
            draw.text((temp_x, text_y), num_part, fill=1, font=self._status_font)
            deg_x = temp_x + num_w + 1
            deg_y = 3  # aligned cleanly with top of digits inside 14px bar
            draw.rectangle([deg_x, deg_y, deg_x + 2, deg_y + 2], fill=0, outline=1)
            draw.text((deg_x + deg_w + 1, text_y), "C", fill=1, font=self._status_font)

    def _draw_speech_bubble(
        self, draw: ImageDraw.ImageDraw, caption: str, tick: int, is_sleep: bool
    ) -> None:
        # Allocate 140x79 speech bubble on upper-right (x=107..246, y=17..95) with 3px clearance below 14px bar
        bx0, by0, bx1, by1 = 107, 17, 246, 95
        draw.rounded_rectangle([bx0 + 1, by0 + 1, bx1 + 1, by1 + 1], radius=7, outline=0, width=1)
        draw.rounded_rectangle([bx0, by0, bx1, by1], radius=7, fill=1, outline=0, width=1)

        # Gentle synchronized tail pulse pointing left toward the portrait
        tail_y = 56 + (-1 if tick % 4 in (1, 2) else 0)
        draw.polygon([(bx0, tail_y - 5), (bx0 - 6, tail_y), (bx0, tail_y + 5)], fill=1, outline=0)
        draw.line([(bx0, tail_y - 4), (bx0, tail_y + 4)], fill=1, width=1)

        text_pad_x = 7
        text_pad_y = 5
        max_w = (bx1 - bx0) - 2 * text_pad_x
        max_h = (by1 - by0) - 2 * text_pad_y
        clean_caption = sanitize_caption(caption)

        chosen_font = self._caption_fonts[-1]
        chosen_lines: list[str] = [clean_caption]
        chosen_line_h = 12
        chosen_top_offset = 0

        for font in self._caption_fonts:
            lines = _wrap_text(draw, clean_caption, font, max_w)
            bbox = draw.textbbox((0, 0), "Ag", font=font)
            glyph_h = max(9, bbox[3] - bbox[1])
            line_h = glyph_h + 3
            total_h = len(lines) * line_h - 3
            if total_h <= max_h:
                chosen_font = font
                chosen_lines = lines
                chosen_line_h = line_h
                chosen_top_offset = bbox[1]
                break
            chosen_font = font
            chosen_lines = lines
            chosen_line_h = line_h
            chosen_top_offset = bbox[1]

        max_lines = max(1, (max_h + 3) // chosen_line_h)
        if len(chosen_lines) > max_lines:
            chosen_lines = chosen_lines[:max_lines]
            chosen_lines[-1] = chosen_lines[-1][:-3].rstrip() + "..."

        block_h = len(chosen_lines) * chosen_line_h - 3
        start_y = by0 + text_pad_y + max(0, (max_h - block_h) // 2) - chosen_top_offset

        for idx, line in enumerate(chosen_lines):
            y = start_y + idx * chosen_line_h
            draw.text((bx0 + text_pad_x, y), line, fill=0, font=chosen_font)

        # Bottom-right animated UI indicator: floating mini-z in sleep mode, blinking terminal cursor when awake
        if is_sleep:
            zy = by1 - 9 - (tick % 3) * 2
            zx = bx1 - 11 + (tick % 2)
            draw.line([(zx, zy), (zx + 4, zy)], fill=0, width=1)
            draw.line([(zx + 4, zy), (zx, zy + 4)], fill=0, width=1)
            draw.line([(zx, zy + 4), (zx + 4, zy + 4)], fill=0, width=1)
        elif tick % 2 == 0:
            draw.rectangle([bx1 - 9, by1 - 8, bx1 - 5, by1 - 5], fill=0)

    @staticmethod
    def resolve_info_line(ctx: ResolvedContext) -> str:
        """Return plugin-specific additional info if present, else compact Pi hardware vitals."""
        plugin_info = (ctx.active_context.info_line or "").strip()
        if plugin_info:
            return sanitize_caption(plugin_info, max_length=32)

        amb = ctx.ambient_data or {}
        if amb.get("online") is False:
            cf = amb.get("cabin_fever")
            return f"OFFLINE | CF {int(cf)}%" if cf is not None and int(cf) > 0 else "OFFLINE | LOCAL MODE"

        parts: list[str] = []
        cpu_pct = amb.get("cpu_pct")
        cpu_temp = amb.get("cpu_temp_c")
        mem_pct = amb.get("mem_pct")
        disk_pct = amb.get("disk_pct")

        if cpu_pct is not None:
            parts.append(f"CPU {round(float(cpu_pct))}%")
        if cpu_temp is not None:
            parts.append(f"{round(float(cpu_temp))}C")
        if mem_pct is not None:
            parts.append(f"RAM {round(float(mem_pct))}%")
        if not parts and disk_pct is not None:
            parts.append(f"DSK {round(float(disk_pct))}%")

        if parts:
            return " ".join(parts)

        age = amb.get("sloth_age")
        if isinstance(age, dict) and age.get("days_old") is not None:
            return f"DAY {int(age['days_old'])} | ONLINE"
        return "BYTESLOTH v2.0"

    @staticmethod
    def _measure_with_deg(
        draw: ImageDraw.ImageDraw,
        text: str,
        font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    ) -> float:
        parts = text.split("\u00b0")
        if len(parts) == 1:
            return draw.textlength(text, font=font)
        # Each degree symbol uses 1px left gap + 3px hollow ring + 1px right gap
        return sum(draw.textlength(p, font=font) for p in parts) + (len(parts) - 1) * 5

    def _draw_info_block(self, draw: ImageDraw.ImageDraw, ctx: ResolvedContext) -> None:
        """Draw crisp borderless 140x20 bottom-right info line (x=107..246, y=100..119) under the speech bubble."""
        ix0, iy0, ix1, iy1 = 107, 100, 246, 119

        raw_text = self.resolve_info_line(ctx)
        # Render any standalone `<temp>C` token (e.g. `49C`, `-3C`) with a crisp 3x3 pixel degree ring
        text = re.sub(r"(?<!\w)(-?\d+)C\b", "\\1\u00b0C", raw_text)
        max_w = (ix1 - ix0) - 2  # Borderless strip gets almost full 138px width

        chosen_font = self._info_fonts[-1]
        for font in self._info_fonts:
            if self._measure_with_deg(draw, text, font) <= max_w:
                chosen_font = font
                break

        # Ellipsis-truncate cleanly if an extra-long plugin info_line still exceeds strip width
        if self._measure_with_deg(draw, text, chosen_font) > max_w:
            trimmed = text
            while len(trimmed) > 3 and self._measure_with_deg(draw, trimmed + "..", chosen_font) > max_w:
                trimmed = trimmed[:-1].rstrip(" \u00b0")
            text = trimmed + ".."

        text_w = self._measure_with_deg(draw, text, chosen_font)
        bbox = draw.textbbox((0, 0), "CPU 49C", font=chosen_font)
        text_h = bbox[3] - bbox[1]
        tx = ix0 + max(1, int(((ix1 - ix0) - text_w) // 2))
        ty = iy0 + max(1, int(((iy1 - iy0) - text_h) // 2)) - bbox[1]
        deg_y = iy0 + max(1, int(((iy1 - iy0) - text_h) // 2))

        parts = text.split("\u00b0")
        cursor_x = tx
        for idx, part in enumerate(parts):
            if part:
                draw.text((cursor_x, ty), part, fill=0, font=chosen_font)
                cursor_x += int(round(draw.textlength(part, font=chosen_font)))
            if idx < len(parts) - 1:
                deg_x = cursor_x + 1
                draw.rectangle([deg_x, deg_y, deg_x + 2, deg_y + 2], fill=1, outline=0)
                cursor_x += 5

    def render(
        self, frame_state: ActiveFrameState, ctx: ResolvedContext, anim_frame: int = 0
    ) -> Image.Image:
        """Render a crisp 250x122 1-bit frame using multi-frame sprite[anim_frame % N]."""
        canvas = Image.new("1", (CANVAS_WIDTH, CANVAS_HEIGHT), 1)
        draw = ImageDraw.Draw(canvas)
        draw.fontmode = "1"

        is_sleep = bool(frame_state.is_sleep or ctx.is_sleep_time)
        self._draw_status_bar(draw, ctx, frame_state.badge, anim_frame)

        # Allocate 100x102 portrait viewport on the left (x=1..101, y=18..120, 4px clear below 14px bar)
        frames = self._get_sprite_frames(frame_state.plugin_id, frame_state.emotion)
        sprite = frames[anim_frame % len(frames)]
        sprite_x = 1 + max(0, (PORTRAIT_WIDTH - sprite.width) // 2)
        sprite_y = CANVAS_HEIGHT - 2 - sprite.height
        canvas.paste(sprite, (sprite_x, sprite_y))

        self._draw_speech_bubble(draw, frame_state.caption, anim_frame, is_sleep=is_sleep)
        self._draw_info_block(draw, ctx)

        if is_sleep:
            canvas = ImageOps.invert(canvas.convert("L")).convert("1")

        return canvas
