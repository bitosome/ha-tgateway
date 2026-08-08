from __future__ import annotations

import json
import logging
import os
import secrets
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

LOG = logging.getLogger(__name__)
UI_SETTINGS_FILENAME = "ui_settings.json"


class CleanupSettings(BaseModel):
    max_cache_gb: int = Field(50, ge=1)
    cleanup_after_hours: int = Field(24, ge=1)


class Settings(BaseModel):
    model_config = ConfigDict(extra="ignore")

    port: int = Field(8099, ge=1, le=65535)
    bind_interface: str = "0.0.0.0"
    public_base_url: str = ""
    download_path: Path = Path("/data/torrents")
    state_path: Path = Path("/data/state")
    max_cache_gb: int = Field(50, ge=1)
    max_active_torrents: int = Field(5, ge=1, le=20)
    cleanup_after_hours: int = Field(24, ge=1)
    initial_buffer_mb: int = Field(48, ge=1)
    read_ahead_mb: int = Field(192, ge=1)
    seek_buffer_mb: int = Field(24, ge=1)
    upload_rate_limit_kbps: int = Field(0, ge=0)
    download_rate_limit_kbps: int = Field(0, ge=0)
    max_connections: int = Field(200, ge=20)
    enable_dht: bool = True
    enable_lsd: bool = True
    enable_pex: bool = True
    auth_enabled: bool = True
    api_token: str = ""
    aiostreams_url: str = ""
    aiostreams_uuid: str = ""
    aiostreams_password: str = ""
    metadata_timeout_seconds: int = Field(90, ge=10)
    stream_idle_timeout_seconds: int = Field(30, ge=5)
    playback_token_ttl_seconds: int = Field(86400, ge=300)
    allow_private_torrent_urls: bool = False
    allowed_torrent_url_hosts: list[str] = Field(default_factory=list)
    max_torrent_metadata_mb: int = Field(5, ge=1, le=50)

    @field_validator("public_base_url", "aiostreams_url")
    @classmethod
    def strip_url(cls, value: str) -> str:
        return value.strip().rstrip("/")

    @property
    def initial_buffer_bytes(self) -> int:
        return self.initial_buffer_mb * 1024 * 1024

    @property
    def read_ahead_bytes(self) -> int:
        return self.read_ahead_mb * 1024 * 1024

    @property
    def seek_buffer_bytes(self) -> int:
        return self.seek_buffer_mb * 1024 * 1024

    @property
    def max_cache_bytes(self) -> int:
        return self.max_cache_gb * 1024**3

    @property
    def max_torrent_metadata_bytes(self) -> int:
        return self.max_torrent_metadata_mb * 1024 * 1024


def load_settings(path: str | Path | None = None) -> Settings:
    config_path = Path(path or os.environ.get("TSTREAMER_CONFIG", "/data/options.json"))
    raw: dict[str, Any] = {}
    if config_path.exists():
        with config_path.open("r", encoding="utf-8") as handle:
            raw = json.load(handle)
    settings = Settings.model_validate(raw)
    settings.download_path.mkdir(parents=True, exist_ok=True)
    settings.state_path.mkdir(parents=True, exist_ok=True)

    override_path = settings.state_path / UI_SETTINGS_FILENAME
    if override_path.exists():
        try:
            overrides = CleanupSettings.model_validate_json(
                override_path.read_text(encoding="utf-8")
            )
            settings.max_cache_gb = overrides.max_cache_gb
            settings.cleanup_after_hours = overrides.cleanup_after_hours
            LOG.info(
                "Loaded web UI cleanup settings cache=%sGB retention=%sh",
                settings.max_cache_gb,
                settings.cleanup_after_hours,
            )
        except (OSError, ValidationError) as exc:
            LOG.error("Ignoring invalid web UI settings: %s", exc)

    if settings.auth_enabled and not settings.api_token:
        token_path = settings.state_path / "api_token"
        if token_path.exists():
            settings.api_token = token_path.read_text(encoding="utf-8").strip()
        else:
            settings.api_token = secrets.token_urlsafe(32)
            fd = os.open(token_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(settings.api_token)
            LOG.warning("Generated API token; retrieve it from /data/state/api_token")
    return settings


def save_cleanup_settings(settings: Settings, values: CleanupSettings) -> None:
    """Persist web UI overrides atomically under the add-on's durable state path."""
    settings.state_path.mkdir(parents=True, exist_ok=True)
    path = settings.state_path / UI_SETTINGS_FILENAME
    temporary = path.with_suffix(".tmp")
    payload = values.model_dump_json(indent=2)
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
            handle.write("\n")
        os.replace(temporary, path)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise
    settings.max_cache_gb = values.max_cache_gb
    settings.cleanup_after_hours = values.cleanup_after_hours
