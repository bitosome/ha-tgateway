from __future__ import annotations

import uuid

import pytest
from tstreamer.config import Settings
from tstreamer.engine import Entry, TorrentBusy, TorrentManager
from tstreamer.models import TorrentRecord
from tstreamer.state import StateStore


class Handle:
    def is_valid(self):
        return True


class Session:
    def __init__(self):
        self.removed = []

    def remove_torrent(self, handle, flags):
        self.removed.append((handle, flags))


class Options:
    delete_files = 1


class LT:
    options_t = Options


def manager_for(tmp_path, active_streams: int):
    torrent_id = str(uuid.uuid4())
    settings = Settings(download_path=tmp_path / "torrents", state_path=tmp_path / "state")
    settings.download_path.mkdir(parents=True)
    settings.state_path.mkdir(parents=True)
    payload = settings.download_path / torrent_id
    payload.mkdir()
    (payload / "video.mkv").write_bytes(b"payload")
    record = TorrentRecord(id=torrent_id, source="magnet:test", active_streams=active_streams)
    store = StateStore(settings.state_path / "state.sqlite3")
    store.save(record)
    manager = TorrentManager.__new__(TorrentManager)
    manager.settings = settings
    manager.store = store
    manager.lt = LT()
    manager.session = Session()
    manager.entries = {torrent_id: Entry(record=record, handle=Handle())}
    return manager, torrent_id, payload


@pytest.mark.anyio
async def test_inactive_torrent_is_removed_with_payload(tmp_path):
    manager, torrent_id, payload = manager_for(tmp_path, 0)
    await manager.remove(torrent_id)
    assert torrent_id not in manager.entries
    assert not payload.exists()
    assert manager.store.get(torrent_id) is None
    manager.store.close()


@pytest.mark.anyio
async def test_active_playback_prevents_removal(tmp_path):
    manager, torrent_id, payload = manager_for(tmp_path, 1)
    with pytest.raises(TorrentBusy):
        await manager.remove(torrent_id)
    assert payload.exists()
    assert torrent_id in manager.entries
    manager.store.close()
