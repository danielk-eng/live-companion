"""Персонаж по умолчанию живёт в конкретном городе и имеет друзей;
часовой пояс приложения не зависит от UTC хостинга."""
import os
import time

from fastapi.testclient import TestClient

from apps.companion.app import create_app
from core.env import apply_app_timezone


def test_default_persona_has_city_country_friends(tmp_path):
    client = TestClient(create_app(tmp_path / "data"))
    persona = client.get("/api/state").json()["persona"]
    assert persona["city"]
    assert persona["country"]
    assert len(persona["friends"]) >= 2
    news = client.get("/api/city-news").json()
    assert news["city"] == persona["city"]


def test_reset_restores_city_and_friends(tmp_path):
    client = TestClient(create_app(tmp_path / "data"))
    client.post("/api/reset")
    persona = client.get("/api/state").json()["persona"]
    assert persona["city"] and persona["friends"]


def test_timezone_defaults_to_moscow(monkeypatch):
    monkeypatch.delenv("APP_TZ", raising=False)
    monkeypatch.setenv("TZ", "UTC")
    time.tzset()
    apply_app_timezone()
    assert os.environ["TZ"] == "Europe/Moscow"
    assert time.tzname[0] == "MSK"
