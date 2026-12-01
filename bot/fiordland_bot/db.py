"""SQLite storage.

One file, WAL mode, a single connection guarded by a lock and driven from a
worker thread so the event loop never blocks on disk. Schema changes are
append-only migrations numbered by PRAGMA user_version.
"""

from __future__ import annotations

import asyncio
import sqlite3
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

from .migrations import MIGRATIONS


class Database:
    def __init__(self, path: str | Path) -> None:
        self.path = str(path)
        self._conn: sqlite3.Connection | None = None
        self._lock = asyncio.Lock()

    async def open(self) -> None:
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = await asyncio.to_thread(self._connect)
        await self.migrate()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=5000")
        return conn

    async def close(self) -> None:
        if self._conn is not None:
            await asyncio.to_thread(self._conn.close)
            self._conn = None

    async def migrate(self) -> int:
        async with self._lock:
            return await asyncio.to_thread(self._migrate)

    def _migrate(self) -> int:
        assert self._conn is not None
        version = self._conn.execute("PRAGMA user_version").fetchone()[0]
        for number, sql in enumerate(MIGRATIONS, start=1):
            if number <= version:
                continue
            self._conn.execute("BEGIN")
            try:
                for statement in _split(sql):
                    self._conn.execute(statement)
                self._conn.execute(f"PRAGMA user_version={number}")
                self._conn.execute("COMMIT")
            except Exception:
                self._conn.execute("ROLLBACK")
                raise
        return len(MIGRATIONS)

    async def execute(self, sql: str, params: Sequence[Any] = ()) -> int:
        """Run a write. Returns the last inserted row id."""
        async with self._lock:
            return await asyncio.to_thread(self._execute, sql, params)

    def _execute(self, sql: str, params: Sequence[Any]) -> int:
        assert self._conn is not None
        return self._conn.execute(sql, params).lastrowid or 0

    async def executemany(self, sql: str, rows: Iterable[Sequence[Any]]) -> None:
        async with self._lock:
            await asyncio.to_thread(self._executemany, sql, list(rows))

    def _executemany(self, sql: str, rows: list[Sequence[Any]]) -> None:
        assert self._conn is not None
        self._conn.execute("BEGIN")
        try:
            self._conn.executemany(sql, rows)
            self._conn.execute("COMMIT")
        except Exception:
            self._conn.execute("ROLLBACK")
            raise

    async def one(self, sql: str, params: Sequence[Any] = ()) -> sqlite3.Row | None:
        async with self._lock:
            return await asyncio.to_thread(lambda: self._conn.execute(sql, params).fetchone())

    async def all(self, sql: str, params: Sequence[Any] = ()) -> list[sqlite3.Row]:
        async with self._lock:
            return await asyncio.to_thread(lambda: self._conn.execute(sql, params).fetchall())

    async def scalar(self, sql: str, params: Sequence[Any] = (), default: Any = None) -> Any:
        row = await self.one(sql, params)
        return row[0] if row is not None and row[0] is not None else default

    async def atomic(self, work) -> Any:
        """Run work(conn) inside one transaction on the worker thread."""
        async with self._lock:
            return await asyncio.to_thread(self._atomic, work)

    def _atomic(self, work):
        assert self._conn is not None
        self._conn.execute("BEGIN IMMEDIATE")
        try:
            result = work(self._conn)
            self._conn.execute("COMMIT")
            return result
        except Exception:
            self._conn.execute("ROLLBACK")
            raise


def _split(script: str) -> list[str]:
    """Split a migration into statements. Triggers are not used, so ; is safe."""
    return [part.strip() for part in script.split(";") if part.strip()]
