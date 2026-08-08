from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from tstreamer.config import Settings
from tstreamer.engine import Entry, TorrentManager
from tstreamer.models import TorrentFile, TorrentRecord


class FileStorage:
    """Matches libtorrent 2.0: file_storage does not expose map_file()."""


class TorrentInfo:
    def __init__(self):
        self.map_calls = []

    def files(self):
        return FileStorage()

    def name(self):
        return "Test torrent"

    def num_pieces(self):
        return 32

    def map_file(self, file_index, offset, size):
        self.map_calls.append((file_index, offset, size))
        return SimpleNamespace(piece=10 + offset // 1024)


class Handle:
    def __init__(self, torrent_info):
        self.info = torrent_info
        self.priorities = None
        self.deadlines = []
        self.pause_calls = 0
        self.resume_calls = 0
        self.clear_deadline_calls = 0
        self.unset_flag_calls = []
        self.fail_resume = False

    def torrent_file(self):
        return self.info

    def prioritize_pieces(self, priorities):
        self.priorities = priorities

    def set_piece_deadline(self, piece, deadline):
        self.deadlines.append((piece, deadline))

    def have_piece(self, piece):
        return True

    def is_valid(self):
        return True

    def pause(self):
        self.pause_calls += 1

    def resume(self):
        self.resume_calls += 1
        if self.fail_resume:
            raise RuntimeError("resume failed")

    def clear_piece_deadlines(self):
        self.clear_deadline_calls += 1

    def info_hashes(self):
        return SimpleNamespace(v1="a" * 40, v2=None)

    def unset_flags(self, flags):
        self.unset_flag_calls.append(flags)


class Store:
    def __init__(self):
        self.saved = []

    def save(self, record):
        self.saved.append(record.model_copy(deep=True))


def streaming_fixture():
    manager = TorrentManager.__new__(TorrentManager)
    manager.settings = Settings(
        initial_buffer_mb=1,
        read_ahead_mb=1,
        seek_buffer_mb=1,
    )
    torrent_info = TorrentInfo()
    handle = Handle(torrent_info)
    manager.store = Store()
    entry = Entry(record=TorrentRecord(id="test", source="magnet:test"), handle=handle)
    item = TorrentFile(
        index=9,
        path="series/129. episode.avi",
        name="129. episode.avi",
        size=8 * 1024,
        video=True,
    )
    return manager, torrent_info, handle, entry, item


@pytest.mark.anyio
async def test_piece_priorities_map_offsets_through_torrent_info():
    manager, torrent_info, handle, entry, item = streaming_fixture()

    await manager._apply_priorities(
        entry, item, cursor=0, urgent_bytes=2048, ahead_bytes=4096
    )

    assert torrent_info.map_calls == [(9, 0, 1), (9, 2047, 1), (9, 4095, 1)]
    assert handle.priorities[10:12] == [7, 7]
    assert handle.priorities[12:14] == [6, 6]


@pytest.mark.anyio
async def test_buffer_wait_maps_selected_file_through_torrent_info():
    manager, torrent_info, _, entry, item = streaming_fixture()

    await manager._wait_for_file_range(entry, item, 2048, 3071)

    assert torrent_info.map_calls == [(9, 2048, 1), (9, 3071, 1)]
    assert list(entry.buffered_ranges) == [[2048, 3071]]


@pytest.mark.anyio
async def test_last_stream_pauses_download_and_next_stream_resumes_it():
    manager, _, handle, entry, _ = streaming_fixture()
    manager.settings.stream_idle_timeout_seconds = 0

    async with manager._active_stream(entry):
        assert entry.record.active_streams == 1
        assert entry.record.status == "downloading"
        assert handle.resume_calls == 1
        assert handle.pause_calls == 0

    assert entry.record.active_streams == 0
    assert entry.idle_pause_task is not None
    await entry.idle_pause_task
    assert entry.record.status == "paused"
    assert handle.pause_calls == 1
    assert handle.clear_deadline_calls == 1

    async with manager._active_stream(entry):
        assert handle.resume_calls == 2

    assert entry.idle_pause_task is not None
    await entry.idle_pause_task
    assert handle.pause_calls == 2


@pytest.mark.anyio
async def test_one_of_multiple_streams_ending_does_not_pause_torrent():
    manager, _, handle, entry, _ = streaming_fixture()
    manager.settings.stream_idle_timeout_seconds = 0

    async with manager._active_stream(entry):
        async with manager._active_stream(entry):
            assert entry.record.active_streams == 2
            assert handle.resume_calls == 1
        assert entry.record.active_streams == 1
        assert handle.pause_calls == 0

    assert entry.record.active_streams == 0
    assert entry.idle_pause_task is not None
    await entry.idle_pause_task
    assert handle.pause_calls == 1


@pytest.mark.anyio
async def test_new_stream_cancels_pending_idle_pause():
    manager, _, handle, entry, _ = streaming_fixture()
    manager.settings.stream_idle_timeout_seconds = 60

    async with manager._active_stream(entry):
        pass
    pending_pause = entry.idle_pause_task
    assert pending_pause is not None

    async with manager._active_stream(entry):
        assert pending_pause.cancelled() or pending_pause.cancelling()
        assert handle.pause_calls == 0

    assert entry.idle_pause_task is not None
    entry.idle_pause_task.cancel()
    await asyncio.gather(entry.idle_pause_task, return_exceptions=True)


@pytest.mark.anyio
async def test_resume_failure_does_not_leak_active_stream_count():
    manager, _, handle, entry, _ = streaming_fixture()
    handle.fail_resume = True

    with pytest.raises(RuntimeError, match="resume failed"):
        async with manager._active_stream(entry):
            pass

    assert entry.record.active_streams == 0
    assert entry.idle_pause_task is not None
    entry.idle_pause_task.cancel()
    await asyncio.gather(entry.idle_pause_task, return_exceptions=True)


def test_metadata_ready_without_playback_pauses_payload_download():
    manager, _, handle, entry, _ = streaming_fixture()
    manager.lt = SimpleNamespace(
        torrent_flags=SimpleNamespace(upload_mode="upload-mode")
    )
    manager._load_files = lambda value: None

    manager._metadata_received(entry)

    assert handle.unset_flag_calls == ["upload-mode"]
    assert handle.resume_calls == 0
    assert handle.pause_calls == 1
    assert entry.record.status == "paused"


@pytest.mark.anyio
async def test_late_metadata_alert_respects_playback_idle_grace():
    manager, _, handle, entry, _ = streaming_fixture()
    manager.lt = SimpleNamespace(
        torrent_flags=SimpleNamespace(upload_mode="upload-mode")
    )
    manager._load_files = lambda value: None
    entry.idle_pause_task = asyncio.create_task(asyncio.sleep(60))

    manager._metadata_received(entry)

    assert handle.pause_calls == 0
    assert entry.record.status == "downloading"
    entry.idle_pause_task.cancel()
    await asyncio.gather(entry.idle_pause_task, return_exceptions=True)
