from __future__ import annotations

import uuid

import httpx
import pytest

from tstreamer.api import create_app
from tstreamer.config import Settings
from tstreamer.models import TorrentRecord


class DashboardManager:
    def __init__(self):
        self.torrent_id = str(uuid.uuid4())
        self.added = []
        self.removed = []

    async def dashboard(self):
        return {
            "status": "ok",
            "version": "0.2.0",
            "cacheBytes": 1024,
            "cacheLimitBytes": 2048,
            "maxActiveTorrents": 5,
            "torrents": [],
        }

    async def add(self, request):
        self.added.append(request)
        return TorrentRecord(
            id=self.torrent_id, source=request.magnet or request.infoHash or "url"
        )

    async def remove(self, torrent_id):
        self.removed.append(torrent_id)

    async def cleanup(self):
        return [self.torrent_id]


def web_app(tmp_path):
    settings = Settings(
        state_path=tmp_path / "state",
        download_path=tmp_path / "data",
        api_token="secret",
    )
    manager = DashboardManager()
    return create_app(settings, manager), manager


@pytest.mark.anyio
async def test_ingress_ui_and_status(tmp_path):
    app, _ = web_app(tmp_path)
    transport = httpx.ASGITransport(app=app, client=("172.30.32.2", 1234))
    async with httpx.AsyncClient(
        transport=transport, base_url="http://gateway"
    ) as client:
        page = await client.get(
            "/",
            headers={"X-Ingress-Path": "/api/hassio_ingress/example"},
        )
        status = await client.get("/ui/api/status")
        version = await client.get("/version")

    assert page.status_code == 200
    assert '<base href="/api/hassio_ingress/example/">' in page.text
    assert "tGateway" in page.text
    assert status.json()["cacheBytes"] == 1024
    assert version.json()["name"] == "tGateway"


@pytest.mark.anyio
async def test_ui_rejects_direct_lan_client(tmp_path):
    app, _ = web_app(tmp_path)
    transport = httpx.ASGITransport(app=app, client=("192.168.1.50", 1234))
    async with httpx.AsyncClient(
        transport=transport, base_url="http://gateway"
    ) as client:
        response = await client.get("/")

    assert response.status_code == 403


@pytest.mark.anyio
async def test_ui_mutations_use_ingress_authentication(tmp_path):
    app, manager = web_app(tmp_path)
    transport = httpx.ASGITransport(app=app, client=("172.30.32.2", 1234))
    async with httpx.AsyncClient(
        transport=transport, base_url="http://gateway"
    ) as client:
        added = await client.post(
            "/ui/api/torrents", json={"magnet": "magnet:?xt=urn:btih:test"}
        )
        removed = await client.delete(f"/ui/api/torrents/{manager.torrent_id}")
        cleanup = await client.post("/ui/api/cleanup")

    assert added.status_code == 201
    assert manager.added[0].magnet == "magnet:?xt=urn:btih:test"
    assert removed.status_code == 204
    assert manager.removed == [manager.torrent_id]
    assert cleanup.json() == {"removed": [manager.torrent_id]}


@pytest.mark.anyio
async def test_ui_updates_and_persists_cleanup_settings(tmp_path):
    app, manager = web_app(tmp_path)
    transport = httpx.ASGITransport(app=app, client=("172.30.32.2", 1234))
    async with httpx.AsyncClient(
        transport=transport, base_url="http://gateway"
    ) as client:
        initial = await client.get("/ui/api/settings")
        updated = await client.put(
            "/ui/api/settings",
            json={"max_cache_gb": 75, "cleanup_after_hours": 12},
        )

    assert initial.json() == {
        "maxCacheGb": 50,
        "cleanupAfterHours": 24,
        "cleanupIntervalMinutes": 15,
    }
    assert updated.status_code == 200
    assert updated.json() == {
        "maxCacheGb": 75,
        "cleanupAfterHours": 12,
        "cleanupIntervalMinutes": 15,
        "removed": [manager.torrent_id],
    }
    assert app.state.settings.max_cache_gb == 75
    assert app.state.settings.cleanup_after_hours == 12
    assert (app.state.settings.state_path / "ui_settings.json").exists()


@pytest.mark.anyio
async def test_ui_rejects_invalid_cleanup_settings(tmp_path):
    app, _ = web_app(tmp_path)
    transport = httpx.ASGITransport(app=app, client=("172.30.32.2", 1234))
    async with httpx.AsyncClient(
        transport=transport, base_url="http://gateway"
    ) as client:
        response = await client.put(
            "/ui/api/settings",
            json={"max_cache_gb": 0, "cleanup_after_hours": 24},
        )

    assert response.status_code == 422


@pytest.mark.anyio
async def test_ui_creates_private_stremio_manifest_url(tmp_path):
    app, _ = web_app(tmp_path)
    transport = httpx.ASGITransport(app=app, client=("172.30.32.2", 1234))
    async with httpx.AsyncClient(
        transport=transport, base_url="http://gateway"
    ) as client:
        response = await client.get("/ui/api/integration")
        manifest = await client.get(response.json()["manifestPath"])

    payload = response.json()
    assert payload["publicBaseUrl"] is None
    assert payload["manifestUrl"] is None
    assert payload["manifestPath"].startswith("/stremio/")
    assert payload["manifestPath"].endswith("/manifest.json")
    assert manifest.status_code == 200
    assert manifest.json()["name"] == "tGateway"
    assert manifest.json()["resources"] == ["stream"]
    assert manifest.headers["access-control-allow-origin"] == "*"
