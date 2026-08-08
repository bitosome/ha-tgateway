from __future__ import annotations

import pytest
from tstreamer.adapter import AIOStreamsAdapter
from tstreamer.config import Settings
from tstreamer.models import TorrentRecord
from tstreamer.security import PlaybackSigner


class Manager:
    def __init__(self):
        self.requests = []

    async def add(self, request):
        self.requests.append(request)
        return TorrentRecord(id="9bb1383f-6887-4587-bf2d-869655fbbb9e", source="magnet:test")


@pytest.mark.anyio
async def test_cached_url_passes_through_and_uncached_is_rewritten():
    manager = Manager()
    adapter = AIOStreamsAdapter(Settings(aiostreams_url="http://aio"), manager)

    async def fake_search(_type, _id):
        return [
            {"url": "https://cdn.example/cached.mkv", "type": "debrid", "cached": True, "name": "RD"},
            {
                "url": None,
                "type": "p2p",
                "cached": None,
                "infoHash": "a" * 40,
                "fileIdx": 11,
                "filename": "Show.S01E11.mkv",
                "sources": ["tracker:udp://tracker.example:80"],
                "addon": "Prowlarr",
            },
        ]

    adapter._search = fake_search
    result = await adapter.streams(
        "series", "tt123:1:11", "http://192.168.0.13:8099", PlaybackSigner("secret", 3600)
    )
    assert result["streams"][0]["url"] == "https://cdn.example/cached.mkv"
    assert result["streams"][1]["url"].startswith(
        "http://192.168.0.13:8099/resolve/" + "a" * 40
    )
    assert manager.requests == []
