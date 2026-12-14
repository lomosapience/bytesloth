"""Display driver strategy factory."""

from __future__ import annotations

from app.config import Settings
from app.display.base import DisplayDriver
from app.display.mock import MockDisplayDriver


def create_display_driver(settings: Settings) -> DisplayDriver:
    """Instantiate the configured display backend (`mock` or `waveshare_v4`)."""
    if settings.display_backend == "waveshare_v4":
        from app.display.waveshare_v4 import WaveshareV4DisplayDriver

        return WaveshareV4DisplayDriver(
            spi_bus=settings.epd_spi_bus,
            spi_device=settings.epd_spi_device,
            rst_pin=settings.epd_rst_pin,
            dc_pin=settings.epd_dc_pin,
            busy_pin=settings.epd_busy_pin,
            pwr_pin=settings.epd_pwr_pin,
            full_refresh_every=settings.full_refresh_every,
        )
    return MockDisplayDriver(full_refresh_every=settings.full_refresh_every)
