import pytest
"""Параллельный доступ к одному SQLite-соединению из пула потоков.

Регрессия: страница отдавала 500 (sqlite3.InterfaceError: bad parameter
or other API misuse), когда страница одновременно грузила ленту,
календарь и привычки.
"""

from concurrent.futures import ThreadPoolExecutor

from core.db import connect


def test_locked_connection_concurrent_reads_writes(tmp_path):
    conn = connect(tmp_path / "t.db")
    conn.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, v INTEGER)")
    conn.commit()

    def work(i: int) -> int:
        cur = conn.execute("INSERT INTO t (v) VALUES (?)", (i,))
        conn.commit()
        rows = conn.execute("SELECT v FROM t WHERE v <= ?", (i,)).fetchall()
        assert cur.lastrowid > 0
        return len(rows)

    with ThreadPoolExecutor(16) as ex:
        list(ex.map(work, range(400)))
    assert conn.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 400


def test_locked_connection_transaction_and_cursor_api(tmp_path):
    conn = connect(tmp_path / "t.db")
    with conn:
        conn.execute("CREATE TABLE t (v)")
        conn.executemany("INSERT INTO t VALUES (?)", [(1,), (2,), (3,)])
    cur = conn.execute("SELECT v FROM t ORDER BY v")
    assert cur.fetchone()[0] == 1
    assert [r[0] for r in cur] == [2, 3]
    assert cur.fetchone() is None

