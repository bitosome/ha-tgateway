from __future__ import annotations

import base64
import html
import json
import logging
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from typing import Any
from urllib.parse import quote

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.responses import (
    HTMLResponse,
    JSONResponse,
    PlainTextResponse,
    RedirectResponse,
    StreamingResponse,
)

from . import __version__
from .adapter import AIOStreamsAdapter
from .config import CleanupSettings, Settings, save_cleanup_settings
from .engine import (
    MetadataTimeout,
    SelectionRequired,
    TorrentBusy,
    TorrentError,
    TorrentManager,
    TorrentNotFound,
)
from .models import SelectRequest, TorrentCreate
from .ranges import RangeNotSatisfiable, parse_range
from .security import PlaybackSigner
from .web import UI_CSS, UI_HTML, UI_JS

LOG = logging.getLogger(__name__)


def create_app(settings: Settings, manager: Any | None = None) -> FastAPI:
    owns_manager = manager is None
    manager = manager or TorrentManager(settings)
    signer = PlaybackSigner(
        settings.api_token or "local-development", settings.playback_token_ttl_seconds
    )
    adapter = AIOStreamsAdapter(settings, manager)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        if owns_manager:
            await manager.start()
        yield
        if owns_manager:
            await manager.stop()

    app = FastAPI(
        title="Local Torrent Stream Gateway",
        version=__version__,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.manager = manager
    app.state.signer = signer
    rate_windows: dict[str, deque[float]] = defaultdict(deque)

    @app.middleware("http")
    async def safety_middleware(request: Request, call_next):
        if request.method in {"POST", "PUT", "PATCH"}:
            try:
                length = int(request.headers.get("content-length", "0") or 0)
            except ValueError:
                return JSONResponse(
                    {"detail": "invalid content length"}, status_code=400
                )
            if length > settings.max_torrent_metadata_bytes:
                return JSONResponse(
                    {"detail": "request body too large"}, status_code=413
                )
        if request.url.path.startswith(("/api/", "/ui/api/", "/stremio/", "/resolve/")):
            key = request.client.host if request.client else "unknown"
            now = time.monotonic()
            window = rate_windows[key]
            while window and window[0] < now - 60:
                window.popleft()
            if len(window) >= 120:
                return JSONResponse({"detail": "rate limit exceeded"}, status_code=429)
            window.append(now)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        if request.url.path.startswith("/stremio/"):
            response.headers["Access-Control-Allow-Origin"] = "*"
        if request.url.path == "/" or request.url.path.startswith("/ui/"):
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; style-src 'self'; script-src 'self'; "
                "img-src 'self' data:; connect-src 'self'; frame-ancestors 'self'"
            )
        return response

    def require_api_token(authorization: str | None = Header(None)) -> None:
        if not settings.auth_enabled:
            return
        expected = f"Bearer {settings.api_token}"
        import hmac

        if not authorization or not hmac.compare_digest(authorization, expected):
            raise HTTPException(status_code=401, detail="invalid bearer token")

    def require_playback(request: Request, expires: int, signature: str) -> None:
        if not settings.auth_enabled:
            return
        if not signer.verify(request.url.path, expires, signature):
            raise HTTPException(
                status_code=401, detail="invalid or expired playback signature"
            )

    def require_ingress(request: Request) -> None:
        client_host = request.client.host if request.client else ""
        if client_host not in {"172.30.32.2", "127.0.0.1", "::1"}:
            raise HTTPException(
                status_code=403,
                detail="web UI is available through Home Assistant Ingress",
            )

    def public_url(request: Request) -> str:
        return settings.public_base_url or str(request.base_url).rstrip("/")

    @app.exception_handler(TorrentNotFound)
    async def not_found_handler(_: Request, exc: TorrentNotFound):
        return JSONResponse({"detail": f"torrent not found: {exc}"}, status_code=404)

    @app.exception_handler(TorrentBusy)
    async def busy_handler(_: Request, exc: TorrentBusy):
        return JSONResponse({"detail": str(exc)}, status_code=409)

    @app.exception_handler(MetadataTimeout)
    async def timeout_handler(_: Request, exc: MetadataTimeout):
        return JSONResponse({"detail": str(exc)}, status_code=504)

    @app.exception_handler(SelectionRequired)
    async def selection_handler(_: Request, exc: SelectionRequired):
        return JSONResponse(
            {"detail": str(exc), "selection": exc.result.model_dump(mode="json")},
            status_code=409,
        )

    @app.exception_handler(TorrentError)
    async def torrent_error_handler(_: Request, exc: TorrentError):
        return JSONResponse({"detail": str(exc)}, status_code=400)

    @app.get("/health")
    async def health():
        return {"status": "ok", "version": __version__}

    @app.get("/version")
    async def version():
        return {
            "name": "Local Torrent Stream Gateway",
            "version": __version__,
            "engine": "libtorrent-rasterbar",
            "api": 1,
        }

    @app.get("/", response_class=HTMLResponse, dependencies=[Depends(require_ingress)])
    async def web_ui(request: Request):
        ingress_base = request.headers.get("x-ingress-path", "/")
        if not ingress_base.startswith("/") or any(
            char in ingress_base for char in "\r\n"
        ):
            ingress_base = "/"
        ingress_base = html.escape(f"{ingress_base.rstrip('/')}/", quote=True)
        return HTMLResponse(UI_HTML.replace("__INGRESS_BASE__", ingress_base))

    @app.get(
        "/ui/app.css",
        response_class=PlainTextResponse,
        dependencies=[Depends(require_ingress)],
    )
    async def web_ui_css():
        return PlainTextResponse(UI_CSS, media_type="text/css")

    @app.get(
        "/ui/app.js",
        response_class=PlainTextResponse,
        dependencies=[Depends(require_ingress)],
    )
    async def web_ui_js():
        return PlainTextResponse(UI_JS, media_type="text/javascript")

    @app.get("/ui/api/status", dependencies=[Depends(require_ingress)])
    async def web_ui_status():
        return await manager.dashboard()

    @app.post(
        "/ui/api/torrents", status_code=201, dependencies=[Depends(require_ingress)]
    )
    async def web_ui_add_torrent(body: TorrentCreate):
        return (await manager.add(body)).model_dump(
            mode="json", exclude={"source", "request"}
        )

    @app.delete(
        "/ui/api/torrents/{torrent_id}",
        status_code=204,
        dependencies=[Depends(require_ingress)],
    )
    async def web_ui_delete_torrent(torrent_id: str):
        await manager.remove(torrent_id)
        return Response(status_code=204)

    @app.post("/ui/api/cleanup", dependencies=[Depends(require_ingress)])
    async def web_ui_cleanup():
        return {"removed": await manager.cleanup()}

    def cleanup_settings_response() -> dict[str, int]:
        return {
            "maxCacheGb": settings.max_cache_gb,
            "cleanupAfterHours": settings.cleanup_after_hours,
            "cleanupIntervalMinutes": 15,
        }

    @app.get("/ui/api/settings", dependencies=[Depends(require_ingress)])
    async def web_ui_settings():
        return cleanup_settings_response()

    @app.put("/ui/api/settings", dependencies=[Depends(require_ingress)])
    async def web_ui_update_settings(body: CleanupSettings):
        save_cleanup_settings(settings, body)
        removed = await manager.cleanup()
        return {**cleanup_settings_response(), "removed": removed}

    @app.get("/ui/api/integration", dependencies=[Depends(require_ingress)])
    async def web_ui_integration():
        manifest_path = f"/stremio/{signer.adapter_token()}/manifest.json"
        base = settings.public_base_url.rstrip("/")
        return {
            "publicBaseUrl": base or None,
            "manifestPath": manifest_path,
            "manifestUrl": f"{base}{manifest_path}" if base else None,
        }

    @app.post(
        "/api/torrents", status_code=201, dependencies=[Depends(require_api_token)]
    )
    async def add_torrent(body: TorrentCreate):
        return (await manager.add(body)).model_dump(
            mode="json", exclude={"source", "request"}
        )

    @app.post(
        "/api/torrents/file", status_code=201, dependencies=[Depends(require_api_token)]
    )
    async def add_torrent_file(
        request: Request,
        file_index: int | None = Query(None, alias="fileIndex", ge=0),
        preferred_file: str | None = Query(
            None, alias="preferredFile", max_length=1024
        ),
        season: int | None = Query(None, ge=0),
        episode: int | None = Query(None, ge=0),
        absolute_episode: int | None = Query(None, alias="absoluteEpisode", ge=0),
    ):
        content_type = request.headers.get("content-type", "").split(";", 1)[0]
        if content_type not in {"application/x-bittorrent", "application/octet-stream"}:
            raise HTTPException(
                status_code=415, detail="expected raw BitTorrent metadata"
            )
        body = bytearray()
        async for chunk in request.stream():
            body.extend(chunk)
            if len(body) > settings.max_torrent_metadata_bytes:
                raise HTTPException(
                    status_code=413, detail="torrent metadata is too large"
                )
        hint = TorrentCreate(
            infoHash="0" * 40,
            fileIndex=file_index,
            preferredFile=preferred_file,
            season=season,
            episode=episode,
            absoluteEpisode=absolute_episode,
        )
        record = await manager.add_torrent_file(bytes(body), hint)
        return record.model_dump(mode="json", exclude={"source", "request"})

    @app.get("/api/torrents/{torrent_id}", dependencies=[Depends(require_api_token)])
    async def get_torrent(torrent_id: str):
        return (await manager.get(torrent_id)).model_dump(
            mode="json", exclude={"source", "request"}
        )

    @app.delete(
        "/api/torrents/{torrent_id}",
        status_code=204,
        dependencies=[Depends(require_api_token)],
    )
    async def delete_torrent(torrent_id: str):
        await manager.remove(torrent_id)
        return Response(status_code=204)

    @app.get(
        "/api/torrents/{torrent_id}/files", dependencies=[Depends(require_api_token)]
    )
    async def torrent_files(torrent_id: str):
        return {
            "files": [
                item.model_dump() for item in await manager.list_files(torrent_id)
            ]
        }

    @app.post(
        "/api/torrents/{torrent_id}/select", dependencies=[Depends(require_api_token)]
    )
    async def select_file(torrent_id: str, body: SelectRequest):
        return (await manager.select(torrent_id, body)).model_dump(mode="json")

    @app.get(
        "/api/torrents/{torrent_id}/debug", dependencies=[Depends(require_api_token)]
    )
    async def torrent_debug(torrent_id: str):
        return (await manager.debug(torrent_id)).model_dump(mode="json")

    @app.post("/api/cleanup", dependencies=[Depends(require_api_token)])
    async def cleanup():
        return {"removed": await manager.cleanup()}

    @app.get("/api/integration", dependencies=[Depends(require_api_token)])
    async def integration(request: Request):
        base = public_url(request)
        return {
            "stremioManifestUrl": f"{base}/stremio/{signer.adapter_token()}/manifest.json",
            "aiostreamsSearchUrl": (
                f"{settings.aiostreams_url}/api/v1/search"
                if settings.aiostreams_url
                else None
            ),
            "cachedDebridPassThrough": True,
            "localFallbackTypes": ["p2p", "uncached-with-infoHash"],
        }

    async def stream_response(
        request: Request,
        torrent_id: str,
        file_index: int,
        range_header: str | None,
        head_only: bool,
        expires: int,
        signature: str,
    ):
        require_playback(request, expires, signature)
        files = await manager.list_files(torrent_id)
        item = next(
            (value for value in files if value.index == file_index and value.video),
            None,
        )
        if not item:
            raise HTTPException(status_code=404, detail="video file not found")
        try:
            requested = parse_range(range_header, item.size)
        except RangeNotSatisfiable as exc:
            return Response(
                status_code=416,
                headers={
                    "Content-Range": f"bytes */{item.size}",
                    "Accept-Ranges": "bytes",
                },
                content=str(exc),
            )
        partial = range_header is not None
        headers = {
            "Accept-Ranges": "bytes",
            "Content-Length": str(requested.length),
            "Content-Type": manager.content_type(torrent_id, file_index),
            "Content-Disposition": f"inline; filename*=UTF-8''{quote(item.name)}",
            "Cache-Control": "no-store",
        }
        if partial:
            headers["Content-Range"] = requested.content_range
        response_status = 206 if partial else 200
        if head_only:
            return Response(status_code=response_status, headers=headers)
        return StreamingResponse(
            manager.stream_bytes(
                torrent_id, file_index, requested.start, requested.end
            ),
            status_code=response_status,
            headers=headers,
            media_type=headers["Content-Type"],
        )

    @app.get("/stream/{torrent_id}/{file_index}")
    async def stream_get(
        request: Request,
        torrent_id: str,
        file_index: int,
        expires: int = Query(...),
        signature: str = Query(...),
        range_header: str | None = Header(None, alias="Range"),
    ):
        return await stream_response(
            request, torrent_id, file_index, range_header, False, expires, signature
        )

    @app.head("/stream/{torrent_id}/{file_index}")
    async def stream_head(
        request: Request,
        torrent_id: str,
        file_index: int,
        expires: int = Query(...),
        signature: str = Query(...),
        range_header: str | None = Header(None, alias="Range"),
    ):
        return await stream_response(
            request, torrent_id, file_index, range_header, True, expires, signature
        )

    @app.get("/play/{torrent_id}")
    async def resolve_play(
        request: Request,
        torrent_id: str,
        expires: int = Query(...),
        signature: str = Query(...),
    ):
        require_playback(request, expires, signature)
        result = await manager.select(torrent_id)
        selected = result.selected
        assert selected is not None
        path = f"/stream/{torrent_id}/{selected.index}"
        new_expiry, new_signature = signer.sign(path)
        return RedirectResponse(
            f"{public_url(request)}{path}?expires={new_expiry}&signature={new_signature}",
            status_code=307,
        )

    @app.get("/resolve/{info_hash}")
    async def resolve_torrent(
        request: Request,
        info_hash: str,
        payload: str = Query(..., max_length=16384),
        expires: int = Query(...),
        signature: str = Query(...),
    ):
        signed_target = f"{request.url.path}?payload={payload}"
        if settings.auth_enabled and not signer.verify(
            signed_target, expires, signature
        ):
            raise HTTPException(
                status_code=401, detail="invalid or expired resolver signature"
            )
        try:
            padding = "=" * (-len(payload) % 4)
            values = json.loads(base64.urlsafe_b64decode(payload + padding))
            torrent_request = TorrentCreate(infoHash=info_hash, **values)
        except Exception as exc:
            raise HTTPException(
                status_code=400, detail="invalid resolver payload"
            ) from exc
        record = await manager.add(torrent_request)
        if torrent_request.fileIndex is not None:
            path = f"/stream/{record.id}/{torrent_request.fileIndex}"
        else:
            path = f"/play/{record.id}"
        new_expiry, new_signature = signer.sign(path)
        return RedirectResponse(
            f"{public_url(request)}{path}?expires={new_expiry}&signature={new_signature}",
            status_code=307,
        )

    manifest = {
        "id": "org.local.torrent.stream.gateway",
        "version": __version__,
        "name": "AIOStreams + Local Torrent Fallback",
        "description": "AIOStreams results with local HTTP fallback for uncached torrents",
        "resources": ["stream"],
        "types": ["movie", "series", "anime"],
        "catalogs": [],
        "idPrefixes": ["tt", "tmdb:", "kitsu:"],
        "behaviorHints": {"configurable": False, "p2p": False},
    }

    def require_adapter_token(access_token: str) -> None:
        import hmac

        if settings.auth_enabled and not hmac.compare_digest(
            access_token, signer.adapter_token()
        ):
            raise HTTPException(status_code=401, detail="invalid adapter token")

    @app.get("/stremio/{access_token}/manifest.json")
    async def stremio_manifest(access_token: str):
        require_adapter_token(access_token)
        return manifest

    @app.get("/stremio/{access_token}/stream/{media_type}/{media_id}.json")
    async def stremio_streams(
        request: Request, access_token: str, media_type: str, media_id: str
    ):
        require_adapter_token(access_token)
        try:
            return await adapter.streams(
                media_type, media_id, public_url(request), signer
            )
        except httpx.HTTPStatusError as exc:
            LOG.warning("AIOStreams search HTTP error: %s", exc)
            raise HTTPException(
                status_code=502, detail="AIOStreams search request failed"
            ) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    return app
