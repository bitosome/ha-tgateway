from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field, model_validator


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class TorrentCreate(BaseModel):
    magnet: str | None = Field(None, max_length=32768)
    infoHash: str | None = Field(None, min_length=32, max_length=64)
    torrentUrl: str | None = Field(None, max_length=4096)
    preferredFile: str | None = Field(None, max_length=1024)
    fileIndex: int | None = Field(None, ge=0)
    season: int | None = Field(None, ge=0, le=10000)
    episode: int | None = Field(None, ge=0, le=100000)
    absoluteEpisode: int | None = Field(None, ge=0, le=100000)
    episodeTitle: str | None = Field(None, max_length=512)
    mediaId: str | None = Field(None, max_length=512)
    trackers: list[str] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def exactly_one_source(self) -> TorrentCreate:
        supplied = sum(bool(v) for v in (self.magnet, self.infoHash, self.torrentUrl))
        if supplied != 1:
            raise ValueError("exactly one of magnet, infoHash, or torrentUrl is required")
        return self


class TorrentFile(BaseModel):
    index: int
    path: str
    name: str
    size: int
    offset: int = 0
    video: bool = False


class SelectionCandidate(BaseModel):
    index: int
    path: str
    size: int
    score: int
    reasons: list[str]


class SelectionResult(BaseModel):
    selected: TorrentFile | None = None
    candidates: list[SelectionCandidate] = Field(default_factory=list)
    diagnostic: str | None = None


class TorrentRecord(BaseModel):
    id: str
    source: str
    info_hash: str | None = None
    name: str | None = None
    status: Literal[
        "adding", "metadata", "downloading", "seeding", "paused", "error", "removed"
    ] = "adding"
    selected_file_index: int | None = None
    selected_file: str | None = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)
    last_playback_at: datetime | None = None
    active_streams: int = 0
    error: str | None = None
    request: TorrentCreate | None = None


class SelectRequest(BaseModel):
    fileIndex: int | None = Field(None, ge=0)
    preferredFile: str | None = Field(None, max_length=1024)
    season: int | None = Field(None, ge=0)
    episode: int | None = Field(None, ge=0)
    absoluteEpisode: int | None = Field(None, ge=0)
    episodeTitle: str | None = Field(None, max_length=512)


class DebugInfo(BaseModel):
    name: str | None
    infoHash: str | None
    selectedFile: str | None
    selectedFileIndex: int | None
    progress: float
    downloadRate: int
    uploadRate: int
    peers: int
    seeds: int
    bufferedRanges: list[list[int]]
    requestedRanges: list[list[int]]
