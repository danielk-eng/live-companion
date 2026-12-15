"""Serverless-вход live-companion для Vercel: ASGI-приложение app по корню /.

SQLite живёт в /tmp (остальная ФС read-only). Необязательная
персистентность: если задан DATABASE_URL / POSTGRES_URL, база на холодном
старте скачивается из таблицы app_state_kv (ключ — имя репозитория), а после
каждого изменившего её запроса заливается обратно. Фоновых процессов нет.
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

KEY = "live-companion"
_TMP = Path("/tmp") if os.environ.get("VERCEL") else ROOT / ".data"
_DATA_DIR = _TMP / "live-companion" / "companion"
os.environ.setdefault("COMPANION_DATA_DIR", str(_DATA_DIR))
_DB_FILE = Path(os.environ["COMPANION_DATA_DIR"]) / "companion.db"

_PG_URL = (os.environ.get("DATABASE_URL") or os.environ.get("POSTGRES_URL")
           or os.environ.get("POSTGRES_URL_NON_POOLING"))

_DDL = ("CREATE TABLE IF NOT EXISTS app_state_kv (app text PRIMARY KEY, "
        "data bytea NOT NULL, updated_at timestamptz NOT NULL DEFAULT now())")


def _pg():
    import psycopg
    return psycopg.connect(_PG_URL, connect_timeout=10)


def _store_get():
    try:
        with _pg() as conn, conn.cursor() as cur:
            cur.execute(_DDL)
            cur.execute("SELECT data, updated_at FROM app_state_kv WHERE app=%s", (KEY,))
            row = cur.fetchone()
            return (bytes(row[0]), row[1]) if row else None
    except Exception:
        return None


def _store_stamp():
    try:
        with _pg() as conn, conn.cursor() as cur:
            cur.execute("SELECT updated_at FROM app_state_kv WHERE app=%s", (KEY,))
            row = cur.fetchone()
            return row[0] if row else None
    except Exception:
        return None


def _store_put(data):
    try:
        with _pg() as conn, conn.cursor() as cur:
            cur.execute(_DDL)
            cur.execute(
                "INSERT INTO app_state_kv(app, data, updated_at) VALUES (%s, %s, now()) "
                "ON CONFLICT(app) DO UPDATE SET data=excluded.data, updated_at=now() "
                "RETURNING updated_at",
                (KEY, data))
            row = cur.fetchone()
            return row[0] if row else None
    except Exception:
        return None


_known_stamp = None
if _PG_URL:
    _got = _store_get()
    if _got:
        _DB_FILE.parent.mkdir(parents=True, exist_ok=True)
        _DB_FILE.write_bytes(_got[0])
        _known_stamp = _got[1]

from apps.companion.app import create_app  # noqa: E402

app = create_app()


@asynccontextmanager
async def _no_ticker(_app):
    # Фонового тикера на serverless нет: «жизнь» догоняется лениво (catch_up).
    yield


if os.environ.get("VERCEL"):
    app.router.lifespan_context = _no_ticker


class _PersistMiddleware:
    """Заливает базу в Postgres после ответа, если её хэш изменился."""

    def __init__(self, inner):
        self.inner = inner
        self._last = None

    async def _sync(self):
        if not _DB_FILE.is_file():
            return
        data = _DB_FILE.read_bytes()
        h = hashlib.sha256(data).hexdigest()
        if h != self._last:
            global _known_stamp
            stamp = await asyncio.to_thread(_store_put, data)
            if stamp is not None:
                _known_stamp = stamp
            self._last = h

    async def _pull(self):
        """Подтягивает снимок, если другой инстанс записал более новый.

        Без этого параллельные инстансы serverless держат каждый свою
        копию в /tmp, и перезагрузка страницы то видит, то не видит
        сохранённые действия.
        """
        global _known_stamp
        stamp = await asyncio.to_thread(_store_stamp)
        if stamp is None or stamp == _known_stamp:
            return
        got = await asyncio.to_thread(_store_get)
        if not got:
            return
        from core.db import replace_contents
        await asyncio.to_thread(replace_contents, _DB_FILE, got[0])
        _known_stamp = got[1]
        self._last = hashlib.sha256(_DB_FILE.read_bytes()).hexdigest() \
            if _DB_FILE.is_file() else None

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.inner(scope, receive, send)
            return
        await self._pull()

        async def wrapped(message):
            if (message["type"] == "http.response.body"
                    and not message.get("more_body")):
                await self._sync()
            await send(message)

        await self.inner(scope, receive, wrapped)


if _PG_URL:
    app.add_middleware(_PersistMiddleware)
