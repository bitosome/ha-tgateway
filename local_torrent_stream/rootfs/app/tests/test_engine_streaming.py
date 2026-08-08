from __future__ import annotations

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


def streaming_fixture():
    manager = TorrentManager.__new__(TorrentManager)
    manager.settings = Settings(
        initial_buffer_mb=1,
        read_ahead_mb=1,
        seek_buffer_mb=1,
    )
    torrent_info = TorrentInfo()
    handle = Handle(torrent_info)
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
