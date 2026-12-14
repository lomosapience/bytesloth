"""In-memory mock display backend for local macOS development and CI testing."""

from __future__ import annotations

import logging
import threading
from datetime import datetime, timezone

from PIL import Image

from app.display.base import DisplayDriver, image_to_png_bytes
from app.models import DisplayStatus

logger = logging.getLogger(__name__)


class MockDisplayDriver(DisplayDriver):
    """Stores the latest 250x122 1-bit PNG in memory and logs refresh cycles."""

    def __init__(self, full_refresh_every: int = 8) -> None:
        self._lock = threading.Lock()
        self._latest_png: bytes | None = None
        self._status = DisplayStatus(
            backend="mock",
            full_refresh_every=full_refresh_every,
        )

    def update(
        self, image: Image.Image, force_full: bool = False, quiet: bool = False
    ) -> DisplayStatus:
        if image.size != (250, 122):
            raise ValueError(f"Expected 250x122 image, got {image.size}")

        png_bytes = image_to_png_bytes(image)
        now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")

        with self._lock:
            is_first = self._status.total_updates == 0
            needs_full = (
                is_first
                or force_full
                or self._status.partial_since_full >= self._status.full_refresh_every
            )
            mode = "full" if needs_full else "partial"

            self._latest_png = png_bytes
            self._status.total_updates += 1
            self._status.last_refresh_mode = mode
            self._status.partial_since_full = 0 if needs_full else self._status.partial_since_full + 1
            self._status.last_updated_iso = now_iso
            snapshot = self._status.model_copy()

        log_fn = logger.debug if quiet else logger.info
        log_fn(
            "MockDisplay updated (%s refresh, total=%d, partial_streak=%d/%d, bytes=%d)",
            mode,
            snapshot.total_updates,
            snapshot.partial_since_full,
            snapshot.full_refresh_every,
            len(png_bytes),
        )
        return snapshot

    def get_latest_png(self) -> bytes | None:
        with self._lock:
            return self._latest_png

    def get_status(self) -> DisplayStatus:
        with self._lock:
            return self._status.model_copy()
