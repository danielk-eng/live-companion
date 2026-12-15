"""Ночью первое сообщение будит персонажа, дальше идёт обычный разговор."""

from fastapi.testclient import TestClient

from apps.companion.app import create_app


def test_night_message_wakes_and_then_normal_dialogue(tmp_path, monkeypatch):
    client = TestClient(create_app(tmp_path / "data"))
    engine = client.app.state.engine
    monkeypatch.setattr(engine, "_asleep", lambda ts=None: True)

    assert client.get("/api/state").json()["sleeping"] is True
    first = client.post("/api/chat", json={"text": "Привет! Меня зовут Аня"}).json()
    assert first.get("woke_up") is True
    assert first["bubbles"][0].startswith("мм?")
    assert len(first["bubbles"]) >= 2
    assert "просыпаюсь" in first["bubbles"][0]

    state = client.get("/api/state").json()
    assert state["sleeping"] is False
    assert state["night_awake"] is True

    second = client.post("/api/chat", json={"text": "Расскажи, что нового"}).json()
    assert not second.get("woke_up")
    assert not second["reply"].startswith("мм?")
    assert second["reply"] not in ("мм… я уже сплю. давай утром, ладно?",)

    msgs = client.get("/api/messages").json()["messages"]
    kinds = [m["kind"] for m in msgs]
    assert "sleepy" in kinds
    texts = [m["text"] for m in msgs]
    user_i = texts.index("Привет! Меня зовут Аня")
    sleepy_i = next(i for i, m in enumerate(msgs) if m["kind"] == "sleepy")
    assert sleepy_i == user_i + 1
