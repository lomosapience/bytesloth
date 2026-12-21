"""Application configuration loaded from environment variables and .env."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Display backend
    display_backend: Literal["mock", "waveshare_v4"] = "mock"

    # Priority LLM / Gemini AI configuration (auto-seeds ./data/models_chain.json on first boot)
    llm_base_url: str = ""
    llm_model: str = ""
    llm_api_key: str = ""
    llm_provider_name: str = "Local LLM"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash-lite"
    llm_router_config: str = "config/llm_router.yaml"
    llm_router_enabled: bool = True

    # Local clock, AI brain refresh, animation ticker, daily evolution & sleep schedule (24h HH:MM)
    timezone: str = "Europe/Stockholm"
    refresh_interval_minutes: int = Field(default=15, ge=1, le=1440)
    spotlight_every_n_cycles: int = Field(default=4, ge=1, le=20)
    mock_anim_interval_sec: float = Field(default=0.33, ge=0.2, le=60.0)
    eink_anim_interval_sec: float = Field(default=3.5, ge=0.5, le=300.0)
    animation_interval_seconds: float | None = Field(default=None, ge=0.0, le=3600.0)
    evolution_enabled: bool = True
    evolution_hour: int = Field(default=23, ge=0, le=23)
    sleep_start: str = "00:30"
    sleep_end: str = "07:30"

    # Waveshare 2.13" V4 SPI & GPIO settings (full refresh every 60 partial ticks or on state change)
    full_refresh_every: int = Field(default=60, ge=1, le=500)
    epd_spi_bus: int = 0
    epd_spi_device: int = 0
    epd_rst_pin: int = 17
    epd_dc_pin: int = 25
    epd_busy_pin: int = 24
    epd_pwr_pin: int = 18

    # Volume-mounted directories, Plugin Registry & HTTP server
    plugins_dir: str = "plugins"
    data_dir: str = "data"
    hub_registry_dir: str = "hub_registry"
    plugin_registry_url: str = (
        "https://raw.githubusercontent.com/lomosapience/bytesloth-plugins/main/registry.json"
    )
    github_registry_token: str = ""
    font_path: str = ""
    host: str = "0.0.0.0"
    port: int = 8080
    log_level: str = "INFO"

    def effective_animation_interval(self) -> float:
        """0.5s (2 FPS) on mock Web UI; EINK_ANIM_INTERVAL_SEC (4.0s / 0.25 FPS) on Waveshare V4."""
        if self.animation_interval_seconds is not None:
            return self.animation_interval_seconds
        return (
            self.mock_anim_interval_sec
            if self.display_backend == "mock"
            else self.eink_anim_interval_sec
        )

    def resolve_path(self, raw_path: str) -> Path:
        path = Path(raw_path)
        if path.is_absolute():
            return path
        return PROJECT_ROOT / path

    @property
    def plugins_path(self) -> Path:
        return self.resolve_path(self.plugins_dir)

    @property
    def data_path(self) -> Path:
        return self.resolve_path(self.data_dir)

    @property
    def hub_registry_path(self) -> Path:
        return self.resolve_path(self.hub_registry_dir)

    @property
    def llm_router_config_path(self) -> Path:
        return self.resolve_path(self.llm_router_config)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
