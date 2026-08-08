from __future__ import annotations

import re
import unicodedata
from pathlib import PurePosixPath

from .models import SelectionCandidate, SelectionResult, TorrentFile

VIDEO_EXTENSIONS = {".mkv", ".mp4", ".m4v", ".avi", ".ts", ".m2ts", ".webm"}
EPISODE_PAIR = re.compile(r"(?i)(?:^|[^a-z0-9])s0*(\d{1,4})[ ._-]*e0*(\d{1,5})(?:[^a-z0-9]|$)")
X_PAIR = re.compile(r"(?i)(?:^|\D)0*(\d{1,4})x0*(\d{1,5})(?:\D|$)")
SINGLE_NUMBER = re.compile(r"(?<!\d)(\d{1,5})(?!\d)")


def normalized(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def safe_metadata_path(path: str) -> bool:
    if not path or "\x00" in path or "\\" in path:
        return False
    pure = PurePosixPath(path)
    return not pure.is_absolute() and all(part not in {"", ".", ".."} for part in pure.parts)


def is_video(path: str) -> bool:
    return PurePosixPath(path).suffix.casefold() in VIDEO_EXTENSIONS


def _portable_title_tokens(value: str | None) -> set[str]:
    if not value:
        return set()
    return {token for token in re.findall(r"[^\W\d_]+", normalized(value), re.UNICODE) if len(token) > 2}


def select_video_file(
    files: list[TorrentFile],
    *,
    file_index: int | None = None,
    preferred_file: str | None = None,
    season: int | None = None,
    episode: int | None = None,
    absolute_episode: int | None = None,
    episode_title: str | None = None,
    ambiguity_margin: int = 5,
) -> SelectionResult:
    videos = [item for item in files if item.video or is_video(item.path)]
    if file_index is not None:
        selected = next((item for item in videos if item.index == file_index), None)
        return SelectionResult(
            selected=selected,
            diagnostic=None if selected else f"file index {file_index} is not a supported video",
        )
    if not videos:
        return SelectionResult(diagnostic="torrent contains no supported video files")

    preferred_norm = normalized(preferred_file or "")
    title_tokens = _portable_title_tokens(episode_title)
    scored: list[SelectionCandidate] = []
    for item in videos:
        path_norm = normalized(item.path)
        stem_norm = normalized(PurePosixPath(item.path).stem)
        score = 0
        reasons: list[str] = []

        if preferred_norm:
            if path_norm == preferred_norm or normalized(item.name) == preferred_norm:
                score += 200
                reasons.append("exact preferred filename")
            elif preferred_norm in path_norm:
                score += 100
                reasons.append("preferred filename contained in path")

        pairs = [(int(s), int(e)) for s, e in EPISODE_PAIR.findall(path_norm)]
        pairs += [(int(s), int(e)) for s, e in X_PAIR.findall(path_norm)]
        if season is not None and episode is not None:
            if (season, episode) in pairs:
                score += 120
                reasons.append("explicit season/episode match")
            elif pairs:
                score -= 180
                reasons.append("explicit season/episode mismatch")

        numbers = [int(value) for value in SINGLE_NUMBER.findall(stem_norm)]
        pure_number = stem_norm.isdecimal()
        requested_numbers = [v for v in (absolute_episode, episode) if v is not None]
        if any(value in numbers for value in requested_numbers):
            score += 90 if pure_number else 55
            reasons.append("absolute/single episode number match")

        if season is not None:
            directory = normalized(str(PurePosixPath(item.path).parent))
            season_pattern = re.compile(
                rf"(?i)(?:(?:season|s|сезон)[ ._-]*0*{season}(?:\D|$)"
                rf"|(?:^|\D)0*{season}[ ._-]*(?:season|сезон)(?:\D|$))"
            )
            if season_pattern.search(directory):
                score += 20
                reasons.append("season directory match")

        if title_tokens:
            path_tokens = _portable_title_tokens(stem_norm)
            overlap = len(title_tokens & path_tokens) / max(1, len(title_tokens))
            if overlap >= 0.5:
                points = round(40 * overlap)
                score += points
                reasons.append("episode title token match")

        scored.append(
            SelectionCandidate(index=item.index, path=item.path, size=item.size, score=score, reasons=reasons)
        )

    scored.sort(key=lambda item: (-item.score, -item.size, item.path))
    if len(videos) == 1:
        return SelectionResult(selected=videos[0], candidates=scored)
    top = scored[0]
    second = scored[1]
    if top.score <= 0:
        return SelectionResult(
            candidates=scored[:10],
            diagnostic="multiple video files found but none matched the requested episode",
        )
    if top.score - second.score <= ambiguity_margin:
        return SelectionResult(
            candidates=scored[:10],
            diagnostic=f"ambiguous file selection: top candidates differ by {top.score - second.score} points",
        )
    selected = next(item for item in videos if item.index == top.index)
    return SelectionResult(selected=selected, candidates=scored[:10])
