"""Дневник показывает события жизни персонажа и истории о друзьях сразу."""

from fastapi.testclient import TestClient

from apps.companion.app import create_app


def test_diary_includes_life_stories(tmp_path):
    client = TestClient(create_app(tmp_path / "data"))
    data = client.get("/api/diary").json()
    assert "life" in data
    assert data["life"], "события жизни должны быть видны до смены даты"
    assert all("[жизнь]" not in item["text"] for item in data["life"])
    assert all({"id", "ts", "text", "demo"} <= set(item) for item in data["life"])
