from __future__ import annotations

import re
from dataclasses import dataclass

RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$")


class RangeNotSatisfiable(ValueError):
    pass


@dataclass(frozen=True)
class ByteRange:
    start: int
    end: int
    total: int

    @property
    def length(self) -> int:
        return self.end - self.start + 1

    @property
    def content_range(self) -> str:
        return f"bytes {self.start}-{self.end}/{self.total}"


def parse_range(value: str | None, size: int) -> ByteRange:
    if size <= 0:
        raise RangeNotSatisfiable("empty resource")
    if not value:
        return ByteRange(0, size - 1, size)
    match = RANGE_RE.fullmatch(value.strip())
    if not match:
        raise RangeNotSatisfiable("only a single byte range is supported")
    raw_start, raw_end = match.groups()
    if not raw_start and not raw_end:
        raise RangeNotSatisfiable("invalid empty range")
    if not raw_start:
        suffix = int(raw_end)
        if suffix <= 0:
            raise RangeNotSatisfiable("invalid suffix range")
        start = max(0, size - suffix)
        end = size - 1
    else:
        start = int(raw_start)
        end = int(raw_end) if raw_end else size - 1
        if start >= size or end < start:
            raise RangeNotSatisfiable("range starts outside resource")
        end = min(end, size - 1)
    return ByteRange(start, end, size)
