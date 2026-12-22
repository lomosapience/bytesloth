"""Waveshare 2.13" V4 (SSD1680) e-ink display driver using gpiozero + spidev.

Built specifically for 64-bit Raspberry Pi OS Bookworm on Raspberry Pi Zero 2 W:
- Uses `gpiozero` (backed by `lgpio` / `/dev/gpiochip0`) + `spidev` (`/dev/spidev0.0`).
- Zero dependency on deprecated `RPi.GPIO`.
- Uses fast `display_partial()` on regular updates and automatically triggers a full
  `display_full()` refresh every `full_refresh_every` cycles (default 8) to prevent ghosting.
- Also keeps the latest PNG in memory so the local web dashboard mirrors the physical screen.
"""

from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timezone
from typing import Any

from PIL import Image

from app.display.base import DisplayDriver, image_to_png_bytes
from app.models import DisplayStatus

logger = logging.getLogger(__name__)

# Native Waveshare 2.13" V4 panel dimensions (portrait controller memory: 122x250)
EPD_NATIVE_WIDTH = 122
EPD_NATIVE_HEIGHT = 250


class WaveshareV4DisplayDriver(DisplayDriver):
    """Drives the Waveshare 2.13inch e-Paper HAT V4 via SPI and gpiozero."""

    def __init__(
        self,
        *,
        spi_bus: int = 0,
        spi_device: int = 0,
        rst_pin: int = 17,
        dc_pin: int = 25,
        busy_pin: int = 24,
        pwr_pin: int = 18,
        full_refresh_every: int = 8,
    ) -> None:
        self._lock = threading.Lock()
        self._png_lock = threading.Lock()
        self._latest_png: bytes | None = None
        self._initialized_base = False
        self._status = DisplayStatus(
            backend="waveshare_v4",
            full_refresh_every=full_refresh_every,
        )

        # Lazy-import Pi hardware libraries so dev/CI on macOS never fails on import
        import spidev
        from gpiozero import DigitalInputDevice, DigitalOutputDevice

        self._rst = DigitalOutputDevice(rst_pin, active_high=True, initial_value=True)
        self._dc = DigitalOutputDevice(dc_pin, active_high=True, initial_value=False)
        self._busy = DigitalInputDevice(busy_pin, pull_up=False)
        self._pwr: Any | None = None
        if pwr_pin >= 0:
            self._pwr = DigitalOutputDevice(pwr_pin, active_high=True, initial_value=True)

        self._spi = spidev.SpiDev()
        self._spi.open(spi_bus, spi_device)
        self._spi.max_speed_hz = 4_000_000
        self._spi.mode = 0b00
        logger.info(
            "Waveshare V4 initialized on SPI %d.%d (RST=%d DC=%d BUSY=%d PWR=%d)",
            spi_bus,
            spi_device,
            rst_pin,
            dc_pin,
            busy_pin,
            pwr_pin,
        )

    # ---- Low-level SPI & SSD1680 V4 commands ----

    def _reset(self) -> None:
        self._rst.on()
        time.sleep(0.02)
        self._rst.off()
        time.sleep(0.002)
        self._rst.on()
        time.sleep(0.02)

    def _send_command(self, cmd: int) -> None:
        self._dc.off()
        self._spi.writebytes([cmd])

    def _send_data(self, data: int) -> None:
        self._dc.on()
        self._spi.writebytes([data])

    def _send_data_bulk(self, data: bytes | bytearray) -> None:
        self._dc.on()
        # spidev writebytes2 handles large buffers efficiently without 4096-byte cap issues
        chunk_size = 4096
        for i in range(0, len(data), chunk_size):
            self._spi.writebytes2(data[i : i + chunk_size])

    def _wait_busy(self, timeout_s: float = 10.0) -> None:
        deadline = time.monotonic() + timeout_s
        while self._busy.value == 1:
            if time.monotonic() > deadline:
                logger.warning("Timed out waiting for Waveshare V4 BUSY pin.")
                break
            time.sleep(0.01)

    def _set_window(self, x_start: int, y_start: int, x_end: int, y_end: int) -> None:
        self._send_command(0x44)  # SET_RAM_X_ADDRESS_START_END_POSITION
        self._send_data((x_start >> 3) & 0xFF)
        self._send_data((x_end >> 3) & 0xFF)

        self._send_command(0x45)  # SET_RAM_Y_ADDRESS_START_END_POSITION
        self._send_data(y_start & 0xFF)
        self._send_data((y_start >> 8) & 0xFF)
        self._send_data(y_end & 0xFF)
        self._send_data((y_end >> 8) & 0xFF)

    def _set_cursor(self, x_start: int, y_start: int) -> None:
        self._send_command(0x4E)  # SET_RAM_X_ADDRESS_COUNTER
        self._send_data(x_start & 0xFF)

        self._send_command(0x4F)  # SET_RAM_Y_ADDRESS_COUNTER
        self._send_data(y_start & 0xFF)
        self._send_data((y_start >> 8) & 0xFF)

    def _init_full(self) -> None:
        if self._pwr is not None:
            self._pwr.on()
        self._reset()
        self._wait_busy()

        self._send_command(0x12)  # SWRESET
        self._wait_busy()

        self._send_command(0x01)  # Driver output control
        self._send_data(0xF9)
        self._send_data(0x00)
        self._send_data(0x00)

        self._send_command(0x11)  # Data entry mode
        self._send_data(0x03)

        self._set_window(0, 0, EPD_NATIVE_WIDTH - 1, EPD_NATIVE_HEIGHT - 1)
        self._set_cursor(0, 0)

        self._send_command(0x3C)  # BorderWaveform
        self._send_data(0x05)

        self._send_command(0x21)  # Display update control
        self._send_data(0x00)
        self._send_data(0x80)

        self._send_command(0x18)  # Built-in temperature sensor
        self._send_data(0x80)
        self._wait_busy()

    def _turn_on_display_full(self) -> None:
        self._send_command(0x22)
        self._send_data(0xF7)
        self._send_command(0x20)
        self._wait_busy()

    def _turn_on_display_partial(self) -> None:
        self._send_command(0x22)
        self._send_data(0xFF)
        self._send_command(0x20)
        self._wait_busy()

    @staticmethod
    def _pack_landscape_buffer(image: Image.Image) -> bytearray:
        """Convert a 250x122 1-bit PIL image into SSD1680 V4 native 122x250 framebuffer."""
        im_mono = image.convert("1")
        if im_mono.size != (250, 122):
            raise ValueError(f"Expected 250x122 image, got {im_mono.size}")

        # Rotate landscape 250x122 -> native portrait 122x250 matching Waveshare 2.13" V4
        rotated = im_mono.transpose(Image.Transpose.ROTATE_90)
        # Pad width from 122 -> 128 pixels (16 bytes per row) with white (1)
        line_bytes = (EPD_NATIVE_WIDTH + 7) // 8  # 16 bytes
        buf = bytearray([0xFF] * (line_bytes * EPD_NATIVE_HEIGHT))
        pixels = rotated.load()

        for y in range(EPD_NATIVE_HEIGHT):
            row_offset = y * line_bytes
            for x in range(EPD_NATIVE_WIDTH):
                if pixels[x, y] == 0:  # Black pixel clears bit
                    buf[row_offset + (x >> 3)] &= ~(0x80 >> (x & 7))
        return buf

    def _display_part_base_image(self, buf: bytearray) -> None:
        self._init_full()
        self._send_command(0x24)  # Write RAM (Black/White)
        self._send_data_bulk(buf)
        self._send_command(0x26)  # Write Previous RAM for subsequent partial diffs
        self._send_data_bulk(buf)
        self._turn_on_display_full()
        self._initialized_base = True

    def _display_partial(self, buf: bytearray) -> None:
        # Short reset wakes panel cleanly before partial update
        self._rst.off()
        time.sleep(0.001)
        self._rst.on()

        self._send_command(0x3C)  # BorderWaveform for partial refresh
        self._send_data(0x80)

        self._send_command(0x01)
        self._send_data(0xF9)
        self._send_data(0x00)
        self._send_data(0x00)

        self._send_command(0x11)
        self._send_data(0x03)

        self._set_window(0, 0, EPD_NATIVE_WIDTH - 1, EPD_NATIVE_HEIGHT - 1)
        self._set_cursor(0, 0)

        self._send_command(0x24)
        self._send_data_bulk(buf)
        self._turn_on_display_partial()

    # ---- Public DisplayDriver interface ----

    def update(
        self, image: Image.Image, force_full: bool = False, quiet: bool = False
    ) -> DisplayStatus:
        png_bytes = image_to_png_bytes(image)
        with self._png_lock:
            self._latest_png = png_bytes
        buf = self._pack_landscape_buffer(image)
        now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")

        with self._lock:
            needs_full = (
                not self._initialized_base
                or force_full
                or self._status.partial_since_full >= self._status.full_refresh_every
            )

            if needs_full:
                self._display_part_base_image(buf)
                mode = "full"
                self._status.partial_since_full = 0
            else:
                self._display_partial(buf)
                mode = "partial"
                self._status.partial_since_full += 1

            self._status.total_updates += 1
            self._status.last_refresh_mode = mode
            self._status.last_updated_iso = now_iso
            snapshot = self._status.model_copy()

        log_fn = logger.debug if quiet else logger.info
        log_fn(
            "Waveshare V4 refreshed (%s, total=%d, partial_streak=%d/%d)",
            mode,
            snapshot.total_updates,
            snapshot.partial_since_full,
            snapshot.full_refresh_every,
        )
        return snapshot

    def get_latest_png(self) -> bytes | None:
        with self._png_lock:
            return self._latest_png

    def get_status(self) -> DisplayStatus:
        with self._lock:
            return self._status.model_copy()

    def sleep(self) -> None:
        with self._lock:
            try:
                self._send_command(0x10)  # DEEP_SLEEP_MODE
                self._send_data(0x01)
                time.sleep(0.05)
                self._initialized_base = False
            except Exception as exc:
                logger.warning("Waveshare V4 deep sleep failed: %s", exc)

    def close(self) -> None:
        self.sleep()
        with self._lock:
            for dev in (self._rst, self._dc, self._busy, self._pwr):
                if dev is not None:
                    try:
                        dev.close()
                    except Exception:
                        pass
            try:
                self._spi.close()
            except Exception:
                pass
