from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path

from .models import TorrentRecord


class StateStore:
    """Small durable registry; libtorrent payloads stay under the torrent directory."""

    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self._lock = threading.RLock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute(
            """
            CREATE TABLE IF NOT EXISTS torrents (
              id TEXT PRIMARY KEY,
              info_hash TEXT,
              payload TEXT NOT NULL
            )
            """
        )
        self._db.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS torrents_hash ON torrents(info_hash) WHERE info_hash IS NOT NULL"
        )
        self._db.commit()

    def save(self, record: TorrentRecord) -> None:
        payload = record.model_dump_json()
        with self._lock:
            self._db.execute(
                "INSERT INTO torrents(id, info_hash, payload) VALUES(?,?,?) "
                "ON CONFLICT(id) DO UPDATE SET info_hash=excluded.info_hash,payload=excluded.payload",
                (record.id, record.info_hash, payload),
            )
            self._db.commit()

    def get(self, torrent_id: str) -> TorrentRecord | None:
        with self._lock:
            row = self._db.execute(
                "SELECT payload FROM torrents WHERE id=?", (torrent_id,)
            ).fetchone()
        return TorrentRecord.model_validate_json(row[0]) if row else None

    def get_by_hash(self, info_hash: str) -> TorrentRecord | None:
        with self._lock:
            row = self._db.execute(
                "SELECT payload FROM torrents WHERE lower(info_hash)=lower(?)", (info_hash,)
            ).fetchone()
        return TorrentRecord.model_validate_json(row[0]) if row else None

    def all(self) -> list[TorrentRecord]:
        with self._lock:
            rows = self._db.execute("SELECT payload FROM torrents").fetchall()
        records = []
        for row in rows:
            try:
                records.append(TorrentRecord.model_validate(json.loads(row[0])))
            except Exception:
                continue
        return records

    def delete(self, torrent_id: str) -> None:
        with self._lock:
            self._db.execute("DELETE FROM torrents WHERE id=?", (torrent_id,))
            self._db.commit()

    def close(self) -> None:
        with self._lock:
            self._db.close()
