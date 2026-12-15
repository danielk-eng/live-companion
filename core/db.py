"""Потокобезопасная обёртка над sqlite3.Connection.

FastAPI выполняет sync-эндпоинты в пуле потоков, а движки держат одно
соединение на приложение (check_same_thread=False). Параллельные
запросы страницы (лента, календарь, привычки грузятся одновременно)
ловили "sqlite3.InterfaceError: bad parameter or other API misuse"
и 500. Обёртка сериализует доступ RLock'ом и сразу материализует
результат запроса, так что курсор не читается вне блокировки.
"""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path
from typing import Any, Iterable, Iterator


class _Result:
    """Материализованный результат execute (интерфейс курсора)."""

    __slots__ = ("_rows", "_pos", "lastrowid", "rowcount", "description")

    def __init__(self, cur: sqlite3.Cursor) -> None:
        self._rows = cur.fetchall() if cur.description else []
        self._pos = 0
        self.lastrowid = cur.lastrowid
        self.rowcount = cur.rowcount
        self.description = cur.description

    def fetchone(self) -> Any:
        if self._pos >= len(self._rows):
            return None
        row = self._rows[self._pos]
        self._pos += 1
        return row

    def fetchall(self) -> list:
        rows = self._rows[self._pos:]
        self._pos = len(self._rows)
        return rows

    def fetchmany(self, size: int = 1) -> list:
        rows = self._rows[self._pos:self._pos + size]
        self._pos += len(rows)
        return rows

    def __iter__(self) -> Iterator:
        while True:
            row = self.fetchone()
            if row is None:
                return
            yield row


class LockedConnection:
    """sqlite3.Connection, доступ к которому сериализован RLock'ом."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn
        self._lock = threading.RLock()

    @property
    def row_factory(self) -> Any:
        return self._conn.row_factory

    @row_factory.setter
    def row_factory(self, value: Any) -> None:
        self._conn.row_factory = value

    def execute(self, sql: str, params: Iterable | dict = ()) -> _Result:
        with self._lock:
            return _Result(self._conn.execute(sql, params))

    def executemany(self, sql: str, seq: Iterable) -> _Result:
        with self._lock:
            return _Result(self._conn.executemany(sql, seq))

    def executescript(self, script: str) -> None:
        with self._lock:
            self._conn.executescript(script)

    def commit(self) -> None:
        with self._lock:
            self._conn.commit()

    def rollback(self) -> None:
        with self._lock:
            self._conn.rollback()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def __enter__(self) -> "LockedConnection":
        # Транзакция "with conn:" держит блокировку целиком.
        self._lock.acquire()
        try:
            self._conn.__enter__()
        except BaseException:
            self._lock.release()
            raise
        return self

    def __exit__(self, *exc: Any) -> Any:
        try:
            return self._conn.__exit__(*exc)
        finally:
            self._lock.release()

    def __getattr__(self, name: str) -> Any:
        return getattr(self._conn, name)


_REGISTRY: list[tuple[str, "LockedConnection"]] = []


def connect(path: str | Path) -> LockedConnection:
    """Открывает SQLite-базу для многопоточного сервера."""
    conn = LockedConnection(
        sqlite3.connect(str(path), check_same_thread=False, timeout=10))
    _REGISTRY.append((str(Path(path).resolve()), conn))
    return conn


def replace_contents(path: str | Path, data: bytes) -> int:
    """Заменяет содержимое открытой базы снимком data через backup API.

    Файл подменять нельзя: соединения приложения уже открыты и держат
    старый inode. backup копирует страницы в открытые соединения.
    Возвращает число обновлённых соединений.
    """
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".remote")
    tmp.write_bytes(data)
    key = str(target.resolve())
    updated = 0
    try:
        src = sqlite3.connect(str(tmp))
        try:
            live = [c for p, c in _REGISTRY if p == key]
            if not live:
                target.write_bytes(data)
                return 0
            for conn in live:
                with conn._lock:
                    src.backup(conn._conn)
                updated += 1
        finally:
            src.close()
    finally:
        tmp.unlink(missing_ok=True)
    return updated
