"""Снимок базы из внешнего хранилища заменяет содержимое открытых соединений."""

import sqlite3

from core import db


def test_replace_contents_updates_open_connection(tmp_path):
    live_path = tmp_path / "live.db"
    conn = db.connect(live_path)
    conn.execute("CREATE TABLE t (v TEXT)")
    conn.execute("INSERT INTO t VALUES ('old')")
    conn.commit()

    other = tmp_path / "other.db"
    src = sqlite3.connect(other)
    src.execute("CREATE TABLE t (v TEXT)")
    src.execute("INSERT INTO t VALUES ('new')")
    src.commit()
    src.close()

    assert db.replace_contents(live_path, other.read_bytes()) == 1
    assert conn.execute("SELECT v FROM t").fetchone()[0] == "new"
    conn.execute("INSERT INTO t VALUES ('after')")
    conn.commit()
    assert conn.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 2
    assert not (tmp_path / "live.db.remote").exists()
