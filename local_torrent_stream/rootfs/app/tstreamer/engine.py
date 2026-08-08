from __future__ import annotations

import asyncio
import logging
import mimetypes
import os
import re
import shutil
import time
import uuid
from collections import deque
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

from . import __version__
from .config import Settings
from .models import (
    DebugInfo,
    SelectionResult,
    SelectRequest,
    TorrentCreate,
    TorrentFile,
    TorrentRecord,
    utc_now,
)
from .security import validate_remote_url
from .selection import is_video, safe_metadata_path, select_video_file
from .state import StateStore

LOG = logging.getLogger(__name__)
HASH_RE = re.compile(r"^(?:[a-f0-9]{40}|[a-f0-9]{64}|[a-z2-7]{32})$", re.IGNORECASE)


class TorrentError(RuntimeError):
    pass


class TorrentNotFound(TorrentError):
    pass


class TorrentBusy(TorrentError):
    pass


class MetadataTimeout(TorrentError):
    pass


class SelectionRequired(TorrentError):
    def __init__(self, result: SelectionResult):
        super().__init__(result.diagnostic or "file selection required")
        self.result = result


@dataclass
class Entry:
    record: TorrentRecord
    handle: Any
    files: list[TorrentFile] = field(default_factory=list)
    requested_ranges: deque[list[int]] = field(default_factory=lambda: deque(maxlen=50))
    buffered_ranges: deque[list[int]] = field(default_factory=lambda: deque(maxlen=50))
    last_range_end: int | None = None
    last_stream_offset: int | None = None
    priority_cursor: int | None = None
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    idle_pause_task: asyncio.Task[None] | None = None


def _libtorrent():
    try:
        import libtorrent as lt  # type: ignore
    except ImportError as exc:
        raise RuntimeError(
            "python3-libtorrent is required to run the torrent engine"
        ) from exc
    return lt


def magnet_for_hash(info_hash: str, trackers: list[str]) -> str:
    value = info_hash.strip()
    if not HASH_RE.fullmatch(value):
        raise TorrentError("invalid BitTorrent info hash")
    if len(value) == 64:
        magnet = f"magnet:?xt=urn:btmh:1220{value.lower()}"
    else:
        magnet = f"magnet:?xt=urn:btih:{value}"
    for tracker in trackers[:100]:
        if (
            tracker.startswith(("http://", "https://", "udp://"))
            and len(tracker) <= 2048
        ):
            magnet += f"&tr={quote(tracker, safe='')}"
    return magnet


class TorrentManager:
    def __init__(self, settings: Settings, store: StateStore | None = None):
        self.settings = settings
        self.store = store or StateStore(settings.state_path / "gateway.sqlite3")
        self.lt = _libtorrent()
        self.session = self._create_session()
        self.entries: dict[str, Entry] = {}
        self._alert_task: asyncio.Task | None = None
        self._cleanup_task: asyncio.Task | None = None
        self._stopping = False
        self._last_status_log = 0.0
        self._dashboard_cache_bytes = 0
        self._dashboard_cache_checked_at = 0.0

    def _session_settings(self) -> dict[str, Any]:
        return {
            "connections_limit": self.settings.max_connections,
            "download_rate_limit": self.settings.download_rate_limit_kbps * 1024,
            "upload_rate_limit": self.settings.upload_rate_limit_kbps * 1024,
            "enable_dht": self.settings.enable_dht,
            "enable_lsd": self.settings.enable_lsd,
            "max_metadata_size": self.settings.max_torrent_metadata_bytes,
            "max_piece_count": 2_000_000,
            "alert_mask": 0x7FFFFFFF,
        }

    def _create_session(self) -> Any:
        session_settings = self._session_settings()
        if self.settings.enable_pex:
            # libtorrent enables ut_metadata, ut_pex, and smart_ban as its
            # default plugins. PEX is an extension, not a settings_pack key.
            return self.lt.session(session_settings)

        session = self.lt.session(session_settings, flags=0)
        session.add_extension("ut_metadata")
        session.add_extension("smart_ban")
        return session

    async def start(self) -> None:
        self._alert_task = asyncio.create_task(
            self._alert_loop(), name="libtorrent-alerts"
        )
        for record in self.store.all():
            if record.status == "removed":
                continue
            try:
                await self._restore(record)
            except Exception as exc:
                LOG.warning("Could not resume torrent %s: %s", record.id, exc)
        self._cleanup_task = asyncio.create_task(
            self._cleanup_loop(), name="torrent-cleanup"
        )

    async def stop(self) -> None:
        self._stopping = True
        requested_resume: list[Path] = []
        for entry in list(self.entries.values()):
            try:
                entry.handle.save_resume_data()
                requested_resume.append(
                    self.settings.state_path / f"{entry.record.id}.fastresume"
                )
            except Exception as exc:
                LOG.warning(
                    "Could not request resume data for %s: %s", entry.record.id, exc
                )
            self._save_record(entry)
        deadline = time.monotonic() + 3
        while requested_resume and time.monotonic() < deadline:
            if all(path.exists() for path in requested_resume):
                break
            await asyncio.sleep(0.1)
        tasks = [
            task
            for task in (
                self._cleanup_task,
                self._alert_task,
                *(entry.idle_pause_task for entry in self.entries.values()),
            )
            if task
        ]
        for task in tasks:
            if task:
                task.cancel()
        await asyncio.gather(
            *tasks,
            return_exceptions=True,
        )
        self.store.close()

    async def _restore(self, record: TorrentRecord) -> None:
        record.active_streams = 0
        save_path = self.settings.download_path / record.id
        params = None
        resume_path = self.settings.state_path / f"{record.id}.fastresume"
        if resume_path.exists():
            params = self.lt.read_resume_data(resume_path.read_bytes())
            params.save_path = str(save_path)
        elif record.source.startswith("magnet:"):
            params = self.lt.parse_magnet_uri(record.source)
            params.save_path = str(save_path)
        else:
            torrent_path = self.settings.state_path / f"{record.id}.torrent"
            if not torrent_path.exists():
                raise TorrentError("no resume or torrent metadata is available")
            params = self.lt.add_torrent_params()
            params.ti = self.lt.torrent_info(str(torrent_path))
            params.save_path = str(save_path)
        params.flags |= self.lt.torrent_flags.upload_mode
        handle = self.session.add_torrent(params)
        entry = Entry(record=record, handle=handle)
        self.entries[record.id] = entry
        if handle.status().has_metadata:
            self._metadata_received(entry)
        LOG.info("Resumed torrent id=%s hash=%s", record.id, record.info_hash)

    async def add(self, request: TorrentCreate) -> TorrentRecord:
        info_hash = request.infoHash
        if info_hash:
            info_hash = info_hash.lower()
            existing = self.store.get_by_hash(info_hash)
            if existing and existing.id in self.entries:
                return self.entries[existing.id].record
        if len(self.entries) >= self.settings.max_active_torrents:
            await self.cleanup()
            if len(self.entries) >= self.settings.max_active_torrents:
                raise TorrentBusy("maximum active torrent count reached")

        if request.torrentUrl:
            return await self.add_torrent_file(
                await self._fetch_torrent(request.torrentUrl), request
            )

        torrent_id = str(uuid.uuid4())
        save_path = self.settings.download_path / torrent_id
        save_path.mkdir(parents=True, exist_ok=False)
        if request.infoHash:
            source = magnet_for_hash(request.infoHash, request.trackers)
        elif request.magnet:
            if not request.magnet.startswith("magnet:?") or len(request.magnet) > 32768:
                raise TorrentError("invalid magnet URI")
            source = request.magnet

        try:
            params = self.lt.parse_magnet_uri(source)
            params.save_path = str(save_path)
            params.storage_mode = self.lt.storage_mode_t.storage_mode_sparse
            # Metadata is untrusted. Upload mode permits metadata exchange but
            # blocks payload pieces until paths and file counts are validated.
            params.flags |= self.lt.torrent_flags.upload_mode
            handle = self.session.add_torrent(params)
        except Exception:
            shutil.rmtree(save_path, ignore_errors=True)
            raise

        record = TorrentRecord(
            id=torrent_id,
            source=source,
            info_hash=info_hash,
            status="metadata",
            request=request,
        )
        entry = Entry(record=record, handle=handle)
        self.entries[torrent_id] = entry
        self._save_record(entry)
        LOG.info(
            "Torrent added id=%s source=%s",
            torrent_id,
            "magnet" if source.startswith("magnet:") else source,
        )
        if handle.status().has_metadata:
            self._metadata_received(entry)
        return record

    async def add_torrent_file(
        self, data: bytes, selection: TorrentCreate | None = None
    ) -> TorrentRecord:
        if not data or len(data) > self.settings.max_torrent_metadata_bytes:
            raise TorrentError("invalid or oversized .torrent metadata")
        try:
            torrent_info = self.lt.torrent_info(self.lt.bdecode(data))
            hashes = torrent_info.info_hashes()
            info_hash = str(hashes.v1 or hashes.v2).lower()
        except Exception as exc:
            raise TorrentError("malformed .torrent metadata") from exc
        existing = self.store.get_by_hash(info_hash)
        if existing and existing.id in self.entries:
            return self.entries[existing.id].record
        if len(self.entries) >= self.settings.max_active_torrents:
            await self.cleanup()
            if len(self.entries) >= self.settings.max_active_torrents:
                raise TorrentBusy("maximum active torrent count reached")

        torrent_id = str(uuid.uuid4())
        save_path = self.settings.download_path / torrent_id
        save_path.mkdir(parents=True, exist_ok=False)
        torrent_path = self.settings.state_path / f"{torrent_id}.torrent"
        try:
            params = self.lt.add_torrent_params()
            params.ti = torrent_info
            params.save_path = str(save_path)
            params.storage_mode = self.lt.storage_mode_t.storage_mode_sparse
            params.flags |= self.lt.torrent_flags.upload_mode
            torrent_path.write_bytes(data)
            handle = self.session.add_torrent(params)
        except Exception:
            shutil.rmtree(save_path, ignore_errors=True)
            torrent_path.unlink(missing_ok=True)
            raise
        request_hint = selection
        if selection:
            request_hint = selection.model_copy(
                update={"magnet": None, "torrentUrl": None, "infoHash": info_hash}
            )
        record = TorrentRecord(
            id=torrent_id,
            source="torrent-file",
            info_hash=info_hash,
            status="metadata",
            request=request_hint,
        )
        entry = Entry(record=record, handle=handle)
        self.entries[torrent_id] = entry
        self._save_record(entry)
        try:
            self._metadata_received(entry)
        except Exception as exc:
            entry.record.status = "error"
            entry.record.error = str(exc)
            self._save_record(entry)
            raise
        LOG.info("Torrent file added id=%s hash=%s", torrent_id, info_hash)
        return record

    async def _fetch_torrent(self, url: str) -> bytes:
        current = url
        async with httpx.AsyncClient(timeout=15, follow_redirects=False) as client:
            for _ in range(5):
                validate_remote_url(
                    current,
                    allow_private=self.settings.allow_private_torrent_urls,
                    allowed_hosts=self.settings.allowed_torrent_url_hosts,
                )
                async with client.stream(
                    "GET", current, headers={"Accept": "application/x-bittorrent"}
                ) as response:
                    if response.status_code in {301, 302, 303, 307, 308}:
                        location = response.headers.get("location")
                        if not location:
                            raise TorrentError("torrentUrl redirect has no location")
                        current = str(response.url.join(location))
                        continue
                    response.raise_for_status()
                    declared = int(response.headers.get("content-length", "0") or 0)
                    if declared > self.settings.max_torrent_metadata_bytes:
                        raise TorrentError("torrent metadata is too large")
                    content = bytearray()
                    async for chunk in response.aiter_bytes():
                        content.extend(chunk)
                        if len(content) > self.settings.max_torrent_metadata_bytes:
                            raise TorrentError("torrent metadata is too large")
                    if not content:
                        raise TorrentError("empty torrent metadata response")
                    return bytes(content)
        raise TorrentError("too many torrentUrl redirects")

    async def get(self, torrent_id: str) -> TorrentRecord:
        entry = self.entries.get(torrent_id)
        if not entry:
            raise TorrentNotFound(torrent_id)
        self._update_record(entry)
        return entry.record

    async def dashboard(self) -> dict[str, Any]:
        torrents: list[dict[str, Any]] = []
        for entry in list(self.entries.values()):
            self._update_record(entry)
            status = entry.handle.status()
            torrents.append(
                {
                    **entry.record.model_dump(
                        mode="json", exclude={"source", "request"}
                    ),
                    "progress": float(status.progress),
                    "downloadRate": int(status.download_rate),
                    "uploadRate": int(status.upload_rate),
                    "peers": int(status.num_peers),
                    "seeds": int(status.num_seeds),
                }
            )
        torrents.sort(key=lambda item: item["created_at"], reverse=True)
        now = time.monotonic()
        if now - self._dashboard_cache_checked_at >= 30:
            self._dashboard_cache_bytes = await asyncio.to_thread(self._cache_size)
            self._dashboard_cache_checked_at = now
        return {
            "status": "ok",
            "version": __version__,
            "cacheBytes": self._dashboard_cache_bytes,
            "cacheLimitBytes": self.settings.max_cache_bytes,
            "maxActiveTorrents": self.settings.max_active_torrents,
            "torrents": torrents,
        }

    async def list_files(self, torrent_id: str, wait: bool = True) -> list[TorrentFile]:
        entry = self._entry(torrent_id)
        if wait:
            await self.wait_metadata(entry)
        if not entry.files and entry.handle.status().has_metadata:
            self._load_files(entry)
        return entry.files

    async def wait_metadata(self, entry: Entry) -> None:
        deadline = time.monotonic() + self.settings.metadata_timeout_seconds
        while True:
            if entry.record.status == "error":
                raise TorrentError(
                    entry.record.error or "torrent metadata was rejected"
                )
            if not entry.handle.is_valid():
                raise TorrentError(
                    "torrent handle became invalid while waiting for metadata"
                )
            if entry.handle.status().has_metadata:
                break
            if time.monotonic() >= deadline:
                raise MetadataTimeout("timed out waiting for torrent metadata")
            await asyncio.sleep(0.25)
        if not entry.files:
            self._metadata_received(entry)

    async def select(
        self, torrent_id: str, request: SelectRequest | None = None
    ) -> SelectionResult:
        entry = self._entry(torrent_id)
        await self.wait_metadata(entry)
        request = request or SelectRequest()
        original = entry.record.request
        result = select_video_file(
            entry.files,
            file_index=request.fileIndex,
            preferred_file=request.preferredFile
            or (original.preferredFile if original else None),
            season=request.season
            if request.season is not None
            else (original.season if original else None),
            episode=request.episode
            if request.episode is not None
            else (original.episode if original else None),
            absolute_episode=(
                request.absoluteEpisode
                if request.absoluteEpisode is not None
                else (original.absoluteEpisode if original else None)
            ),
            episode_title=request.episodeTitle
            or (original.episodeTitle if original else None),
        )
        if not result.selected:
            raise SelectionRequired(result)
        priorities = [0] * len(entry.files)
        priorities[result.selected.index] = 1
        entry.handle.prioritize_files(priorities)
        entry.record.selected_file_index = result.selected.index
        entry.record.selected_file = result.selected.path
        self._save_record(entry)
        LOG.info(
            "Selected file torrent=%s index=%s path=%r",
            torrent_id,
            result.selected.index,
            result.selected.path,
        )
        return result

    async def remove(self, torrent_id: str, delete_files: bool = True) -> None:
        entry = self._entry(torrent_id)
        if entry.record.active_streams:
            raise TorrentBusy("torrent is currently being streamed")
        if entry.idle_pause_task:
            idle_pause_task = entry.idle_pause_task
            idle_pause_task.cancel()
            entry.idle_pause_task = None
            await asyncio.gather(idle_pause_task, return_exceptions=True)
        flags = self.lt.options_t.delete_files if delete_files else 0
        if entry.handle.is_valid():
            self.session.remove_torrent(entry.handle, flags)
        del self.entries[torrent_id]
        self.store.delete(torrent_id)
        for suffix in (".fastresume", ".torrent"):
            (self.settings.state_path / f"{torrent_id}{suffix}").unlink(missing_ok=True)
        if delete_files:
            path = (self.settings.download_path / torrent_id).resolve()
            root = self.settings.download_path.resolve()
            if path.parent == root:
                shutil.rmtree(path, ignore_errors=True)
        LOG.info("Torrent removed id=%s files=%s", torrent_id, delete_files)

    async def cleanup(self) -> list[str]:
        now = utc_now()
        entries = list(self.entries.values())
        expired = [
            entry
            for entry in entries
            if entry.record.active_streams == 0
            and now - (entry.record.last_playback_at or entry.record.created_at)
            > timedelta(hours=self.settings.cleanup_after_hours)
        ]
        removed: list[str] = []
        for entry in expired:
            await self.remove(entry.record.id)
            removed.append(entry.record.id)

        total = self._cache_size()
        if total > self.settings.max_cache_bytes:
            candidates = sorted(
                (
                    entry
                    for entry in self.entries.values()
                    if not entry.record.active_streams
                ),
                key=lambda item: item.record.last_playback_at or item.record.created_at,
            )
            for entry in candidates:
                if total <= self.settings.max_cache_bytes:
                    break
                size = self._directory_size(
                    self.settings.download_path / entry.record.id
                )
                await self.remove(entry.record.id)
                removed.append(entry.record.id)
                total -= size
        return removed

    async def stream_bytes(
        self,
        torrent_id: str,
        file_index: int,
        start: int,
        end: int,
        chunk_size: int = 1024 * 1024,
    ) -> AsyncIterator[bytes]:
        entry = self._entry(torrent_id)
        async with self._active_stream(entry):
            await self.wait_metadata(entry)
            item = next(
                (
                    file
                    for file in entry.files
                    if file.index == file_index and file.video
                ),
                None,
            )
            if not item:
                raise TorrentError("file index is not a supported video")
            if start < 0 or end < start or end >= item.size:
                raise TorrentError("invalid stream byte range")
            await self._prioritize(entry, item, start, end)
            path = self._safe_payload_path(entry.record.id, item.path)
            fd = await self._wait_open(path)
            try:
                offset = start
                while offset <= end:
                    amount = min(chunk_size, end - offset + 1)
                    refresh_distance = max(
                        4 * 1024 * 1024, self.settings.seek_buffer_bytes // 2
                    )
                    if (
                        entry.priority_cursor is None
                        or offset - entry.priority_cursor >= refresh_distance
                    ):
                        await self._apply_priorities(
                            entry,
                            item,
                            offset,
                            self.settings.seek_buffer_bytes,
                            self.settings.read_ahead_bytes,
                        )
                    await self._wait_for_file_range(
                        entry, item, offset, offset + amount - 1
                    )
                    data = await asyncio.to_thread(os.pread, fd, amount, offset)
                    if not data:
                        await asyncio.sleep(0.05)
                        continue
                    yield data
                    offset += len(data)
                    entry.last_stream_offset = offset
                    entry.record.last_playback_at = utc_now()
                    entry.record.updated_at = utc_now()
            finally:
                os.close(fd)

    async def _prioritize(
        self, entry: Entry, item: TorrentFile, start: int, end: int
    ) -> None:
        seek_reference = entry.last_stream_offset
        if seek_reference is None:
            seek_reference = entry.last_range_end
        seek = (
            seek_reference is not None and abs(start - seek_reference) > 2 * 1024 * 1024
        )
        urgent_bytes = self.settings.seek_buffer_bytes
        if start == 0 and entry.last_range_end is None:
            urgent_bytes = self.settings.initial_buffer_bytes
        await self._apply_priorities(
            entry,
            item,
            start,
            urgent_bytes,
            max(self.settings.read_ahead_bytes, urgent_bytes),
            keep_behind=seek,
        )
        entry.requested_ranges.append([start, end])
        entry.last_range_end = end
        if seek:
            LOG.info("Playback seek torrent=%s offset=%d", entry.record.id, start)
        LOG.info(
            "Requested HTTP range torrent=%s file=%d bytes=%d-%d read_ahead=%d",
            entry.record.id,
            item.index,
            start,
            end,
            self.settings.read_ahead_bytes,
        )

    async def _apply_priorities(
        self,
        entry: Entry,
        item: TorrentFile,
        cursor: int,
        urgent_bytes: int,
        ahead_bytes: int,
        keep_behind: bool = False,
    ) -> None:
        ti = entry.handle.torrent_file()
        piece_count = ti.num_pieces()
        first = ti.map_file(item.index, cursor, 1).piece
        urgent_offset = min(item.size - 1, cursor + urgent_bytes - 1)
        last = ti.map_file(item.index, urgent_offset, 1).piece
        ahead_offset = min(item.size - 1, cursor + ahead_bytes - 1)
        ahead_last = ti.map_file(item.index, ahead_offset, 1).piece
        piece_priorities = [0] * piece_count
        for piece in range(first, min(last + 1, piece_count)):
            piece_priorities[piece] = 7
            try:
                entry.handle.set_piece_deadline(piece, max(0, (piece - first) * 50))
            except Exception:
                pass
        for piece in range(last + 1, min(ahead_last + 1, piece_count)):
            piece_priorities[piece] = 6
            try:
                entry.handle.set_piece_deadline(piece, 1000 + (piece - last) * 100)
            except Exception:
                pass
        if keep_behind:
            behind_offset = max(0, cursor - self.settings.seek_buffer_bytes)
            behind_first = ti.map_file(item.index, behind_offset, 1).piece
            for piece in range(behind_first, first):
                piece_priorities[piece] = max(piece_priorities[piece], 2)
        entry.handle.prioritize_pieces(piece_priorities)
        entry.priority_cursor = cursor
        LOG.debug(
            "Piece priorities torrent=%s cursor=%d urgent=%d-%d ahead=%d",
            entry.record.id,
            cursor,
            first,
            last,
            ahead_last,
        )

    async def _wait_for_file_range(
        self, entry: Entry, item: TorrentFile, start: int, end: int
    ) -> None:
        ti = entry.handle.torrent_file()
        first = ti.map_file(item.index, start, 1).piece
        last = ti.map_file(item.index, end, 1).piece
        last_completed = -1
        deadline = time.monotonic() + self.settings.stream_idle_timeout_seconds
        while True:
            completed = sum(
                entry.handle.have_piece(piece) for piece in range(first, last + 1)
            )
            if completed == last - first + 1:
                entry.buffered_ranges.append([start, end])
                return
            if completed > last_completed:
                last_completed = completed
                deadline = time.monotonic() + self.settings.stream_idle_timeout_seconds
            elif time.monotonic() >= deadline:
                raise TorrentError(
                    "torrent download stalled while buffering requested range"
                )
            if not entry.handle.is_valid():
                raise TorrentError("torrent was removed while buffering")
            await asyncio.sleep(0.1)

    async def _wait_open(self, path: Path) -> int:
        deadline = time.monotonic() + self.settings.metadata_timeout_seconds
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
        while True:
            try:
                return os.open(path, flags)
            except FileNotFoundError:
                if time.monotonic() >= deadline:
                    raise TorrentError("payload file was not created in time")
                await asyncio.sleep(0.1)

    @asynccontextmanager
    async def _active_stream(self, entry: Entry):
        was_idle = entry.record.active_streams == 0
        if entry.idle_pause_task:
            entry.idle_pause_task.cancel()
            entry.idle_pause_task = None
        entry.record.active_streams += 1
        entry.record.last_playback_at = utc_now()
        try:
            if was_idle:
                self._resume_download(entry)
            self._save_record(entry)
            yield
        finally:
            entry.record.active_streams = max(0, entry.record.active_streams - 1)
            entry.record.last_playback_at = utc_now()
            if entry.record.active_streams == 0:
                entry.idle_pause_task = asyncio.create_task(
                    self._pause_after_stream_idle(entry),
                    name=f"pause-idle-{entry.record.id}",
                )
            self._save_record(entry)

    async def _pause_after_stream_idle(self, entry: Entry) -> None:
        try:
            await asyncio.sleep(self.settings.stream_idle_timeout_seconds)
            if entry.record.active_streams == 0:
                self._pause_download(entry)
                self._save_record(entry)
        except Exception:
            LOG.exception("Could not pause idle torrent=%s", entry.record.id)
        finally:
            if entry.idle_pause_task is asyncio.current_task():
                entry.idle_pause_task = None

    def _resume_download(self, entry: Entry) -> None:
        if not entry.handle.is_valid():
            return
        entry.handle.resume()
        entry.record.status = "downloading"
        LOG.info("Playback started; resumed torrent=%s", entry.record.id)

    def _pause_download(self, entry: Entry) -> None:
        if not entry.handle.is_valid():
            return
        try:
            entry.handle.clear_piece_deadlines()
        except (AttributeError, RuntimeError):
            pass
        entry.handle.pause()
        entry.priority_cursor = None
        entry.record.status = "paused"
        LOG.info("Playback ended; paused torrent=%s", entry.record.id)

    async def debug(self, torrent_id: str) -> DebugInfo:
        entry = self._entry(torrent_id)
        status = entry.handle.status()
        return DebugInfo(
            name=entry.record.name,
            infoHash=entry.record.info_hash,
            selectedFile=entry.record.selected_file,
            selectedFileIndex=entry.record.selected_file_index,
            progress=float(status.progress),
            downloadRate=int(status.download_rate),
            uploadRate=int(status.upload_rate),
            peers=int(status.num_peers),
            seeds=int(status.num_seeds),
            bufferedRanges=list(entry.buffered_ranges),
            requestedRanges=list(entry.requested_ranges),
        )

    def content_type(self, torrent_id: str, file_index: int) -> str:
        entry = self._entry(torrent_id)
        item = next((file for file in entry.files if file.index == file_index), None)
        if not item:
            return "application/octet-stream"
        return mimetypes.guess_type(item.name)[0] or "application/octet-stream"

    def _entry(self, torrent_id: str) -> Entry:
        try:
            uuid.UUID(torrent_id)
        except ValueError as exc:
            raise TorrentNotFound(torrent_id) from exc
        entry = self.entries.get(torrent_id)
        if not entry:
            raise TorrentNotFound(torrent_id)
        return entry

    def _metadata_received(self, entry: Entry) -> None:
        self._load_files(entry)
        ti = entry.handle.torrent_file()
        entry.record.name = ti.name()
        hashes = entry.handle.info_hashes()
        entry.record.info_hash = str(hashes.v1 or hashes.v2)
        entry.handle.unset_flags(self.lt.torrent_flags.upload_mode)
        if entry.record.active_streams:
            self._resume_download(entry)
        elif entry.idle_pause_task:
            entry.record.status = "downloading"
        else:
            self._pause_download(entry)
        self._save_record(entry)
        LOG.info(
            "Metadata received torrent=%s name=%r files=%d",
            entry.record.id,
            entry.record.name,
            len(entry.files),
        )
        LOG.info(
            "Candidate files torrent=%s videos=%s",
            entry.record.id,
            [f.path for f in entry.files if f.video],
        )

    def _load_files(self, entry: Entry) -> None:
        ti = entry.handle.torrent_file()
        storage = ti.files()
        if storage.num_files() > 10_000:
            self.session.remove_torrent(entry.handle, self.lt.options_t.delete_files)
            raise TorrentError("torrent metadata contains too many files")
        loaded: list[TorrentFile] = []
        for index in range(storage.num_files()):
            path = storage.file_path(index).replace("\\", "/")
            if len(path.encode("utf-8")) > 4096 or not safe_metadata_path(path):
                self.session.remove_torrent(
                    entry.handle, self.lt.options_t.delete_files
                )
                raise TorrentError(f"unsafe path in torrent metadata: {path!r}")
            try:
                if storage.file_flags(index) & self.lt.file_flags_t.flag_symlink:
                    self.session.remove_torrent(
                        entry.handle, self.lt.options_t.delete_files
                    )
                    raise TorrentError("symlinks in torrent metadata are not supported")
            except AttributeError:
                pass
            loaded.append(
                TorrentFile(
                    index=index,
                    path=path,
                    name=Path(path).name,
                    size=int(storage.file_size(index)),
                    offset=int(storage.file_offset(index)),
                    video=is_video(path),
                )
            )
        entry.files = loaded

    def _safe_payload_path(self, torrent_id: str, relative: str) -> Path:
        base = (self.settings.download_path / torrent_id).resolve()
        result = (base / relative).resolve(strict=False)
        if result != base and base not in result.parents:
            raise TorrentError("torrent payload path escaped its storage directory")
        return result

    def _update_record(self, entry: Entry) -> None:
        status = entry.handle.status()
        if status.errc and status.errc.value():
            entry.record.status = "error"
            entry.record.error = status.errc.message()
        elif (
            status.has_metadata
            and entry.record.active_streams == 0
            and entry.idle_pause_task is None
        ):
            entry.record.status = "paused"
        elif status.is_seeding:
            entry.record.status = "seeding"
        elif status.has_metadata:
            entry.record.status = "downloading"
        else:
            entry.record.status = "metadata"
        entry.record.updated_at = utc_now()
        self._save_record(entry)

    def _save_record(self, entry: Entry) -> None:
        entry.record.updated_at = utc_now()
        self.store.save(entry.record)

    async def _alert_loop(self) -> None:
        while True:
            try:
                for alert in self.session.pop_alerts():
                    name = type(alert).__name__
                    if name == "metadata_received_alert":
                        entry = self._entry_for_handle(alert.handle)
                        if entry:
                            try:
                                self._metadata_received(entry)
                            except Exception as exc:
                                entry.record.status = "error"
                                entry.record.error = str(exc)
                                self._save_record(entry)
                    elif name == "save_resume_data_alert":
                        entry = self._entry_for_handle(alert.handle)
                        if entry:
                            data = self.lt.write_resume_data_buf(alert.params)
                            (
                                self.settings.state_path
                                / f"{entry.record.id}.fastresume"
                            ).write_bytes(data)
                    elif name in {"torrent_error_alert", "file_error_alert"}:
                        LOG.error("libtorrent alert: %s", alert)
                now = time.monotonic()
                if now - self._last_status_log >= 30:
                    self._last_status_log = now
                    for entry in self.entries.values():
                        status = entry.handle.status()
                        LOG.info(
                            "Torrent progress id=%s progress=%.3f down=%d up=%d peers=%d seeds=%d active_streams=%d",
                            entry.record.id,
                            status.progress,
                            status.download_rate,
                            status.upload_rate,
                            status.num_peers,
                            status.num_seeds,
                            entry.record.active_streams,
                        )
                await asyncio.sleep(0.2)
            except asyncio.CancelledError:
                raise
            except Exception:
                LOG.exception("Error processing libtorrent alerts")
                await asyncio.sleep(1)

    def _entry_for_handle(self, handle: Any) -> Entry | None:
        return next(
            (entry for entry in self.entries.values() if entry.handle == handle), None
        )

    async def _cleanup_loop(self) -> None:
        while True:
            try:
                await asyncio.sleep(900)
                await self.cleanup()
            except asyncio.CancelledError:
                raise
            except Exception:
                LOG.exception("Automatic cleanup failed")

    def _cache_size(self) -> int:
        return self._directory_size(self.settings.download_path)

    @staticmethod
    def _directory_size(path: Path) -> int:
        total = 0
        for root, _, files in os.walk(path):
            for name in files:
                try:
                    stat = (Path(root) / name).stat()
                    total += (
                        stat.st_blocks * 512
                        if hasattr(stat, "st_blocks")
                        else stat.st_size
                    )
                except OSError:
                    pass
        return total
