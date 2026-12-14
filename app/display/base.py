"""Abstract base interface for ByteSloth display backends."""

from __future__ import annotations

from abc import ABC, abstractmethod
from io import BytesIO

from PIL import Image

from app.models import DisplayStatus


def image_to_png_bytes(image: Image.Image) -> bytes:
    buf = BytesIO()
    image.convert("1").save(buf, format="PNG", optimize=True)
    return buf.getvalue()


class DisplayDriver(ABC):
    """Strategy interface implemented by mock and Waveshare V4 display backends."""

    @abstractmethod
    def update(
        self, image: Image.Image, force_full: bool = False, quiet: bool = False
    ) -> DisplayStatus:
        """Push a 250x122 1-bit PIL image to the display and return updated status."""

    @abstractmethod
    def get_latest_png(self) -> bytes | None:
        """Return the most recently rendered 250x122 1-bit PNG bytes."""

    @abstractmethod
    def get_status(self) -> DisplayStatus:
        """Return current display driver metrics."""

    def sleep(self) -> None:
        """Put display hardware into low-power deep sleep if applicable."""

    def close(self) -> None:
        """Release hardware resources cleanly on shutdown."""
