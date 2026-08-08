from __future__ import annotations

from tstreamer.models import TorrentCreate, TorrentRecord
from tstreamer.state import StateStore


def test_state_survives_service_restart(tmp_path):
    path = tmp_path / "state.sqlite3"
    record = TorrentRecord(
        id="9bb1383f-6887-4587-bf2d-869655fbbb9e",
        source="magnet:?xt=urn:btih:" + "a" * 40,
        info_hash="a" * 40,
        selected_file_index=11,
        selected_file="Ми-ми-мишки/011.mkv",
        request=TorrentCreate(infoHash="a" * 40, absoluteEpisode=11),
    )
    first = StateStore(path)
    first.save(record)
    first.close()

    second = StateStore(path)
    restored = second.get(record.id)
    second.close()
    assert restored is not None
    assert restored.info_hash == "a" * 40
    assert restored.selected_file_index == 11
    assert restored.request and restored.request.absoluteEpisode == 11
