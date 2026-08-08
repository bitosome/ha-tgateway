from __future__ import annotations

import json
from pathlib import Path

from tstreamer.models import TorrentFile
from tstreamer.selection import normalized, safe_metadata_path, select_video_file

FIXTURES = Path(__file__).parent / "fixtures"


def load(name: str) -> list[TorrentFile]:
    return [TorrentFile.model_validate(item) for item in json.loads((FIXTURES / name).read_text())]


def test_selects_explicit_season_episode():
    result = select_video_file(load("season.json"), season=1, episode=11)
    assert result.selected is not None
    assert result.selected.path.endswith("S01E11.mkv")


def test_selects_absolute_episode_in_cyrillic_pack():
    result = select_video_file(load("mimimishki.json"), absolute_episode=11)
    assert result.selected is not None
    assert result.selected.path == "Ми-ми-мишки/011.mkv"


def test_unicode_normalization_matches_preferred_file():
    files = [
        TorrentFile(index=0, path="Сериал/Café.mkv", name="Café.mkv", size=10, video=True),
        TorrentFile(index=1, path="Сериал/Другое.mkv", name="Другое.mkv", size=10, video=True),
    ]
    result = select_video_file(files, preferred_file="Сериал/Cafe\u0301.mkv")
    assert result.selected and result.selected.index == 0
    assert normalized("ЁЖ") == normalized("ЁЖ")


def test_ambiguous_candidates_are_not_silently_selected():
    files = [
        TorrentFile(index=0, path="Show/011.mkv", name="011.mkv", size=10, video=True),
        TorrentFile(index=1, path="Show/11.mkv", name="11.mkv", size=9, video=True),
    ]
    result = select_video_file(files, absolute_episode=11)
    assert result.selected is None
    assert "ambiguous" in (result.diagnostic or "")
    assert len(result.candidates) == 2


def test_russian_season_directory_breaks_duplicate_episode_tie():
    files = [
        TorrentFile(index=0, path="Шоу/1 сезон/011.mkv", name="011.mkv", size=10, video=True),
        TorrentFile(index=1, path="Шоу/2 сезон/011.mkv", name="011.mkv", size=10, video=True),
    ]
    result = select_video_file(files, season=2, episode=11)
    assert result.selected and result.selected.index == 1


def test_path_traversal_and_windows_paths_rejected():
    assert safe_metadata_path("Show/01.mkv")
    assert not safe_metadata_path("../outside.mkv")
    assert not safe_metadata_path("/absolute.mkv")
    assert not safe_metadata_path("C:\\outside.mkv")
