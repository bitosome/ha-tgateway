from __future__ import annotations

import base64
import json
import uuid

import httpx
import pytest
from tstreamer.api import create_app
from tstreamer.config import Settings
from tstreamer.engine import TorrentBusy
from tstreamer.models import SelectionResult, TorrentFile, TorrentRecord


class FakeManager:
    def __init__(self):
        self.torrent_id = str(uuid.uuid4())
        self.data = b"abcdefghijklmnopqrstuvwxyz"
        self.file = TorrentFile(index=0, path="Show/011.mkv", name="011.mkv", size=len(self.data), video=True)
        self.ranges = []
        self.active = False
        self.removed = False
        self.added = []

    async def add(self, request):
        self.added.append(request)
        return TorrentRecord(id=self.torrent_id, source="magnet:test", info_hash=request.infoHash)

    async def list_files(self, torrent_id):
        assert torrent_id == self.torrent_id
        return [self.file]

    def content_type(self, torrent_id, file_index):
        return "video/x-matroska"

    async def stream_bytes(self, torrent_id, file_index, start, end):
        self.active = True
        self.ranges.append([start, end])
        try:
            yield self.data[start : end + 1]
        finally:
            self.active = False

    async def select(self, torrent_id, request=None):
        return SelectionResult(selected=self.file)

    async def remove(self, torrent_id):
        if self.active:
            raise TorrentBusy("torrent is currently being streamed")
        self.removed = True


@pytest.mark.anyio
async def test_range_and_seek_requests(tmp_path):
    manager = FakeManager()
    settings = Settings(state_path=tmp_path / "state", download_path=tmp_path / "data", api_token="secret")
    app = create_app(settings, manager)
    path = f"/stream/{manager.torrent_id}/0"
    expires, signature = app.state.signer.sign(path)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://gateway") as client:
        first = await client.get(
            path, params={"expires": expires, "signature": signature}, headers={"Range": "bytes=0-4"}
        )
        assert first.status_code == 206
        assert first.content == b"abcde"
        assert first.headers["accept-ranges"] == "bytes"
        assert first.headers["content-range"] == "bytes 0-4/26"
        assert first.headers["content-length"] == "5"

        seek = await client.get(
            path, params={"expires": expires, "signature": signature}, headers={"Range": "bytes=20-25"}
        )
        assert seek.content == b"uvwxyz"
        assert manager.ranges == [[0, 4], [20, 25]]


@pytest.mark.anyio
async def test_head_and_unsatisfiable_range(tmp_path):
    manager = FakeManager()
    settings = Settings(state_path=tmp_path / "state", download_path=tmp_path / "data", api_token="secret")
    app = create_app(settings, manager)
    path = f"/stream/{manager.torrent_id}/0"
    expires, signature = app.state.signer.sign(path)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://gateway") as client:
        head = await client.head(path, params={"expires": expires, "signature": signature})
        assert head.status_code == 200
        assert head.headers["content-length"] == "26"
        invalid = await client.get(
            path, params={"expires": expires, "signature": signature}, headers={"Range": "bytes=99-100"}
        )
        assert invalid.status_code == 416
        assert invalid.headers["content-range"] == "bytes */26"


@pytest.mark.anyio
async def test_removal_inactive_and_prevented_while_active():
    manager = FakeManager()
    manager.active = True
    with pytest.raises(TorrentBusy):
        await manager.remove(manager.torrent_id)
    manager.active = False
    await manager.remove(manager.torrent_id)
    assert manager.removed


@pytest.mark.anyio
async def test_signed_lazy_resolver_adds_only_on_click(tmp_path):
    manager = FakeManager()
    settings = Settings(state_path=tmp_path / "state", download_path=tmp_path / "data", api_token="secret")
    app = create_app(settings, manager)
    info_hash = "a" * 40
    path = f"/resolve/{info_hash}"
    payload = base64.urlsafe_b64encode(
        json.dumps({"fileIndex": 0, "season": 1, "episode": 11}).encode()
    ).decode().rstrip("=")
    expires, signature = app.state.signer.sign(f"{path}?payload={payload}")
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://gateway", follow_redirects=False
    ) as client:
        response = await client.get(
            path, params={"payload": payload, "expires": expires, "signature": signature}
        )
    assert response.status_code == 307
    assert f"/stream/{manager.torrent_id}/0" in response.headers["location"]
    assert manager.added[0].episode == 11
