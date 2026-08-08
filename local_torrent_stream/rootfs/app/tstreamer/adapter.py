from __future__ import annotations

import base64
import json
import logging
import re
from typing import Any

import httpx

from .config import Settings

LOG = logging.getLogger(__name__)


class AIOStreamsAdapter:
    """Stremio-facing adapter over AIOStreams' supported Search API."""

    def __init__(self, settings: Settings, manager: Any):
        self.settings = settings
        self.manager = manager

    async def streams(self, media_type: str, media_id: str, public_base_url: str, signer: Any) -> dict:
        results = await self._search(media_type, media_id)
        season, episode = self._episode_numbers(media_type, media_id)
        streams: list[dict[str, Any]] = []
        for result in results:
            url = result.get("url")
            info_hash = result.get("infoHash")
            is_local_fallback = bool(info_hash) and (
                result.get("type") == "p2p" or result.get("cached") is False
            )
            if is_local_fallback:
                trackers = self._trackers(result.get("sources") or [])
                resolver = {
                    "fileIndex": result.get("fileIdx"),
                    "preferredFile": result.get("filename"),
                    "season": season,
                    "episode": episode,
                    "absoluteEpisode": episode,
                    "episodeTitle": (result.get("parsedFile") or {}).get("episodeTitle"),
                    "mediaId": media_id,
                    "trackers": trackers,
                }
                payload = base64.urlsafe_b64encode(
                    json.dumps(resolver, ensure_ascii=False, separators=(",", ":")).encode()
                ).decode().rstrip("=")
                path = f"/resolve/{info_hash}"
                signed_target = f"{path}?payload={payload}"
                expires, signature = signer.sign(signed_target)
                url = (
                    f"{public_base_url}{path}?payload={payload}"
                    f"&expires={expires}&signature={signature}"
                )
                LOG.info(
                    "Rewrote AIOStreams fallback addon=%r hash=%s cached=%s",
                    result.get("addon"),
                    info_hash,
                    result.get("cached"),
                )
            if not url:
                continue
            stream: dict[str, Any] = {
                "url": url,
                "name": result.get("name") or result.get("addon") or "AIOStreams",
                "description": result.get("description") or result.get("filename") or "",
            }
            behavior: dict[str, Any] = {}
            if result.get("filename"):
                behavior["filename"] = result["filename"]
            if result.get("size"):
                behavior["videoSize"] = result["size"]
            if result.get("bingeGroup"):
                behavior["bingeGroup"] = result["bingeGroup"]
            if behavior:
                stream["behaviorHints"] = behavior
            streams.append(stream)
        return {"streams": streams}

    async def _search(self, media_type: str, media_id: str) -> list[dict[str, Any]]:
        if not self.settings.aiostreams_url:
            raise RuntimeError("aiostreams_url is not configured")
        headers = {"Accept": "application/json"}
        if self.settings.aiostreams_uuid or self.settings.aiostreams_password:
            raw = f"{self.settings.aiostreams_uuid}:{self.settings.aiostreams_password}".encode()
            headers["Authorization"] = "Basic " + base64.b64encode(raw).decode()
        async with httpx.AsyncClient(timeout=45) as client:
            response = await client.get(
                f"{self.settings.aiostreams_url}/api/v1/search",
                params={"type": media_type, "id": media_id, "format": "true"},
                headers=headers,
            )
        response.raise_for_status()
        payload = response.json()
        if not payload.get("success"):
            error = payload.get("error") or {}
            raise RuntimeError(error.get("message") or "AIOStreams search failed")
        return (payload.get("data") or {}).get("results") or []

    @staticmethod
    def _episode_numbers(media_type: str, media_id: str) -> tuple[int | None, int | None]:
        if media_type not in {"series", "anime"}:
            return None, None
        numbers = [int(value) for value in re.findall(r"(?::|%3A)(\d+)", media_id, re.IGNORECASE)]
        return (numbers[-2], numbers[-1]) if len(numbers) >= 2 else (None, numbers[-1] if numbers else None)

    @staticmethod
    def _trackers(sources: list[str]) -> list[str]:
        trackers: list[str] = []
        for source in sources:
            value = source.removeprefix("tracker:")
            if value.startswith(("http://", "https://", "udp://")):
                trackers.append(value)
        return trackers
