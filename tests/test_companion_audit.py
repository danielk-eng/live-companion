"""Тесты закрытия пробелов аудита TZ_AUDIT (companion):

- структурированные habits/interests персонажа (персона, пресеты,
  промпт, proactive, API, галерея);
- честное «не знаю» и мягкое несогласие (промпт + офлайн-движок);
- запрет утверждений о чувствах пользователя (промпт + фильтр);
- причина смены настроения (emotion.reason → UI state + журнал).
"""

import re
import time

import pytest
from fastapi.testclient import TestClient

from apps.companion import life, presets
from apps.companion.app import create_app
from core.llm import LLMClient, LLMSettings, sanitize_user_feelings
from core.persona import (PersonaCard, clean_habits, clean_interests,
                          EmotionalState)


@pytest.fixture
def client(tmp_path, monkeypatch):
    app = create_app(data_dir=tmp_path / "data")
    with TestClient(app) as c:
        monkeypatch.setattr(
            app.state.engine, "_asleep", lambda ts=None: False)
        yield c


def offline_chat(system: str, text: str) -> str:
    """Один офлайн-ход через LLMClient без ключа."""
    import asyncio
    client = LLMClient(LLMSettings(api_key=None))
    resp = asyncio.run(client.chat([
        {"role": "system", "content": system},
        {"role": "user", "content": text},
    ]))
    asyncio.run(client.close())
    return resp.content


PERSONA_SYSTEM = (
    "Ты — Мира, собеседник в приложении-компаньоне.\n"
    "Имя: Мира\n"
    "Биография: живёт в небольшом городе, работает редактором, "
    "любит утренний кофе и длинные прогулки\n"
    "Характер: тёплый, любопытный\n"
    "Настроение: ровное\n"
    "Сейчас я: пью кофе\n"
)


# ======================================================================
# 1. Структурированные привычки и интересы персонажа
# ======================================================================

def test_persona_habits_interests_roundtrip():
    p = PersonaCard(habits=[{"slot": "работа", "time": "09:00",
                             "detail": "заказы"}],
                    interests=["комиксы", "кофе"])
    p2 = PersonaCard.from_dict(p.to_dict())
    assert p2.habits[0]["slot"] == "работа"
    assert p2.interests == ["комиксы", "кофе"]


def test_persona_cleaners():
    habits = clean_habits([
        {"slot": "работа", "time": "9:00", "detail": "заказы"},
        {"slot": "сон", "time": "25:99", "detail": "постель"},
        "мусор", {"detail": "без слота"},
    ])
    assert len(habits) == 3
    assert habits[0]["time"] == "9:00"       # \d{1,2}:\d{2} — валидно
    assert habits[1]["time"] == ""          # «25:99» не матчит → чистим
    assert habits[2]["slot"] == "дела"
    assert clean_interests(["а", "А", "б", ""]) == ["а", "б"]
    assert clean_habits("не список") == []
    assert clean_interests({"a": 1}) == []


def test_persona_defaults_have_habits_interests():
    p = PersonaCard()
    assert p.habits and p.interests
    assert p.routine_summary()
    assert any(h["slot"] == "сон" for h in p.habits)


def test_habit_for_time():
    p = PersonaCard(habits=[{"slot": "работа", "time": "10:00",
                             "detail": "дела"},
                            {"slot": "сон", "time": "23:00",
                             "detail": "сон"}])
    import datetime as dt
    ts = dt.datetime(2026, 1, 1, 10, 30).timestamp()
    assert p.habit_for_time(ts)["slot"] == "работа"
    # далеко от всех привычек → None
    ts2 = dt.datetime(2026, 1, 1, 15, 0).timestamp()
    assert p.habit_for_time(ts2) is None


def test_presets_have_structured_fields():
    for p in presets.PRESETS:
        card = presets.persona_for(p["id"])
        assert card.habits, p["id"]
        assert card.interests, p["id"]
    gallery = presets.gallery()
    assert all(g["interests"] for g in gallery)


def test_life_helpers_deterministic():
    ts = time.time()
    assert life.interest_for_day(["а", "б"], ts) in {"а", "б"}
    assert life.interest_for_day([], ts) is None
    assert life.interest_for_day(["а"], ts) == "а"
    h = {"slot": "хобби", "time": "19:00", "detail": "рисую"}
    assert "хобби" in life.habit_proactive(h, "Мира")
    assert "тема" in life.interest_proactive("геймдев", "Мира")


def test_persona_update_habits_interests(client):
    r = client.put("/api/persona", json={
        "habits": [{"slot": "работа", "time": "09:00",
                    "detail": "отчёты"}],
        "interests": ["шахматы", "кофе", "шахматы"],
    })
    assert r.status_code == 200
    persona = r.json()["persona"]
    assert persona["habits"][0]["slot"] == "работа"
    assert persona["interests"] == ["шахматы", "кофе"]  # дедуп
    s = client.get("/api/state").json()
    assert s["persona"]["interests"] == ["шахматы", "кофе"]


def test_habits_interests_in_system_prompt(client):
    engine = client.app.state.engine
    client.put("/api/persona", json={
        "interests": ["шахматы"],
        "habits": [{"slot": "хобби", "time": "20:00",
                    "detail": "партия в шахматы"}]})
    prompt = engine.build_system_prompt([])
    assert "Интересы: шахматы" in prompt
    assert "Распорядок дня:" in prompt
    assert "партия в шахматы" in prompt


def test_habit_interest_daily_memory(client):
    """Раз в день привычка/интерес попадают в память как «жизнь»."""
    engine = client.app.state.engine
    engine._meta_set("habit_day", "2000-01-01")   # «вчера» — прогон нужен
    engine._habit_interest_check(time.time())
    mem = client.get("/api/memory").json()["memory"]
    texts = " ".join(m["text"] for m in mem if m["type"] == "life")
    assert "Тема дня из моих интересов" in texts
    # идемпотентно: повторный вызов в тот же день — без дублей
    n = len([m for m in client.get("/api/memory").json()["memory"]
             if "Тема дня" in m["text"]])
    engine._habit_interest_check(time.time())
    mem2 = client.get("/api/memory").json()["memory"]
    assert len([m for m in mem2 if "Тема дня" in m["text"]]) == n


def test_prompt_contains_honesty_rules(client):
    prompt = client.app.state.engine.build_system_prompt([])
    assert "не знаю" in prompt
    assert "не соглашаться" in prompt
    assert "мне кажется" in prompt


# ======================================================================
# 2. Честное «не знаю» и мягкое несогласие (офлайн-движок)
# ======================================================================

def test_offline_unknown_future():
    reply = offline_chat(PERSONA_SYSTEM, "Что будет завтра?")
    assert "не знаю" in reply.lower() or "не уверена" in reply.lower()


def test_offline_unknown_prediction():
    for text in ("Предскажи, кто победит в выборах?",
                 "А ты не знаешь, сбудется ли это?",
                 "Сколько будет стоить bitcoin через год?"):
        reply = offline_chat(PERSONA_SYSTEM, text)
        assert "не знаю" in reply.lower() or "не уверен" in reply.lower() \
            or "не оракул" in reply.lower() or "пас" in reply.lower(), \
            (text, reply)


def test_offline_disagreement():
    for text in ("Разве не очевидно, что все кошки злы?",
                 "Ты согласна, что я всегда прав?"):
        reply = offline_chat(PERSONA_SYSTEM, text)
        low = reply.lower()
        assert any(w in low for w in
                   ("не соглас", "совсем согласн", "спорн", "не разделя",
                    "не факт", "иначе")), (text, reply)


def test_offline_unknown_via_api(client):
    r = client.post("/api/chat",
                    json={"text": "а ты знаешь, что будет через год?"})
    assert "не знаю" in r.json()["reply"].lower() \
        or "не уверен" in r.json()["reply"].lower()


# ======================================================================
# 3. Не заявлять чувства пользователя
# ======================================================================

def test_sanitize_user_feelings():
    assert "мне кажется" in sanitize_user_feelings(
        "Ты точно чувствуешь, что я не прав.")
    # вопрос — не трогаем
    q = "Что ты чувствуешь по этому поводу?"
    assert sanitize_user_feelings(q) == q
    # условный оборот — не трогаем
    c = "Если ты хочешь, я расскажу подробнее."
    assert sanitize_user_feelings(c) == c
    # усилители убираются
    out = sanitize_user_feelings("Ты же думаешь, что я злюсь.")
    assert "точно" not in out and "мне кажется" in out


def test_offline_replies_never_claim_feelings():
    banned = re.compile(
        r"(?<!мне кажется, )\bты\s+(?:точно\s+|же\s+|ведь\s+)*"
        r"(?:чувствуешь|думаешь|хочешь|веришь|надеешься|"
        r"беспокоишься|скучаешь)", re.IGNORECASE)
    samples = [
        "ты меня понимаешь?",
        "я так устал сегодня, всё бесит",
        "ты думаешь, я дурак?",
        "наверное ты рада меня видеть",
        "расскажи что-нибудь",
        "спасибо за разговор",
    ]
    for msg in samples:
        reply = offline_chat(PERSONA_SYSTEM, msg)
        assert not banned.search(reply), (msg, reply)


def test_api_reply_no_feelings_claim(client):
    r = client.post("/api/chat", json={"text": "ты меня понимаешь?"})
    reply = r.json()["reply"]
    assert not re.search(
        r"\bты\s+(?:точно\s+|же\s+)?(?:чувствуешь|думаешь, что|"
        r"хочешь, что)", reply, re.IGNORECASE), reply


# ======================================================================
# 4. Причина смены настроения
# ======================================================================

def test_emotion_reason_stored_and_cleared():
    e = EmotionalState()
    e.apply(0.5, 0.2, reason="сообщение: «мне грустно»")
    assert "грустно" in e.to_dict()["reason"]
    # roundtrip
    e2 = EmotionalState.from_dict(e.to_dict())
    assert "грустно" in e2.reason
    # затухание к базовой линии очищает причину
    e2.decay(now=e2.updated_at + 24 * 60 * 60)
    assert e2.reason == ""


def test_mood_reason_after_user_message(client):
    engine = client.app.state.engine
    client.post("/api/chat", json={
        "text": "ужасно, всё пропало, я в ярости и отчаянии"})
    s = client.get("/api/state").json()
    assert s["emotion"]["reason"], "ожидалась причина настроения"
    assert "сообщение" in s["emotion"]["reason"]
    # сильный сигнал — запись в журнал адаптации
    ad = client.get("/api/adaptation").json()
    assert any("настроение" in j["signal"] for j in ad["journal"])


def test_mood_reason_from_life_event(client):
    engine = client.app.state.engine
    # событие с сильным негативным сдвигом напрямую
    engine.emotion.apply(-0.3, 0.2, reason="событие дня: тест")
    assert "событие дня" in engine.emotion.to_dict()["reason"]


# ======================================================================
# 5. Галерея/экспорт содержат новые поля
# ======================================================================

def test_export_import_persona_habits(client):
    client.put("/api/persona", json={
        "interests": ["геймдев"],
        "habits": [{"slot": "сон", "time": "04:00", "detail": "ночь"}]})
    exported = client.get("/api/export").json()
    assert exported["persona"]["interests"] == ["геймдев"]
    client.post("/api/reset")
    client.post("/api/import", json=exported)
    s = client.get("/api/state").json()
    assert s["persona"]["interests"] == ["геймдев"]
    assert s["persona"]["habits"][0]["slot"] == "сон"


# ======================================================================
# 6. Причина настроения — человекочитаемая, со стрелкой направления
# ======================================================================

def test_mood_reason_text_direction_and_tone():
    from apps.companion.engine import mood_reason_text, life_reason_text
    sad = mood_reason_text("всё ужасно, меня уволили", -0.8, -0.32)
    assert "грустно" in sad and "↓" in sad and "сообщение" in sad
    happy = mood_reason_text("ура, получилось!", 0.7, 0.28)
    assert "тепло" in happy and "↑" in happy
    # слабый сдвиг не перетирает прошлую причину
    assert mood_reason_text("ок", 0.05, 0.02) == ""
    long = mood_reason_text("слово " * 40, -0.6, -0.2)
    assert "…" in long and len(long) < 160
    ev = life_reason_text("Сломался кран на кухне.", -0.2)
    assert ev.startswith("событие в моей жизни") and "↓" in ev


def test_neutral_message_keeps_previous_reason(client):
    engine = client.app.state.engine
    client.post("/api/chat", json={
        "text": "ужасно, всё пропало, я в ярости и отчаянии"})
    first = client.get("/api/state").json()["emotion"]["reason"]
    assert first
    client.post("/api/chat", json={"text": "ок"})
    assert client.get("/api/state").json()["emotion"]["reason"] == first


def test_ui_has_error_retry_and_mood_note():
    from pathlib import Path
    js = (Path(__file__).resolve().parent.parent
          / "apps/companion/static/app.js").read_text(encoding="utf-8")
    assert "function showSendError" in js and "Повторить" in js
    assert "function addMoodNote" in js
