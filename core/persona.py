"""Персона: карточка характера и эмоциональное состояние.

PersonaCard — имя, черты-слайдеры (0..1), стиль речи, биография.
EmotionalState — точка в пространстве валентность (-1..1) /
возбуждение (0..1), сдвигается событиями и затухает к базовой
линии личности.
"""

from __future__ import annotations

import math
import re
import time
from dataclasses import dataclass, field, asdict


DEFAULT_TRAITS = {
    "openness": 0.7,        # открытость новому
    "warmth": 0.8,          # доброжелательность
    "extraversion": 0.6,    # экстраверсия
    "humor": 0.5,           # юмор
    "curiosity": 0.7,       # любопытство
    "calmness": 0.6,        # спокойствие
}

TRAIT_LABELS = {
    "openness": "Открытость",
    "warmth": "Доброжелательность",
    "extraversion": "Экстраверсия",
    "humor": "Юмор",
    "curiosity": "Любопытство",
    "calmness": "Спокойствие",
}


def clean_friends(raw: object) -> list[dict]:
    """Друзья персонажа: [{name, role, relation}] — только строки, ≤ 10."""
    if not isinstance(raw, list):
        return []
    out = []
    for f in raw[:10]:
        if not isinstance(f, dict):
            continue
        name = str(f.get("name") or "").strip()[:60]
        if not name:
            continue
        out.append({
            "name": name,
            "role": str(f.get("role") or "").strip()[:120],
            "relation": str(f.get("relation") or "").strip()[:120],
        })
    return out


# Слоты распорядка — ориентиры для UI и подсказок (не строгий enum).
HABIT_SLOTS = ("подъём", "работа", "обед", "прогулка", "хобби",
               "вечер", "сон")
_TIME_RE = re.compile(r"^(?:[01]?\d|2[0-3]):[0-5]\d$")

DEFAULT_HABITS: list[dict] = [
    {"slot": "подъём", "time": "07:30",
     "detail": "завтрак и утренняя прогулка"},
    {"slot": "работа", "time": "09:00",
     "detail": "заказы иллюстратора"},
    {"slot": "хобби", "time": "19:00",
     "detail": "акварель и травы на подоконнике"},
    {"slot": "сон", "time": "23:00",
     "detail": "кофе с сериалом, затем постель"},
]
DEFAULT_INTERESTS: list[str] = [
    "акварель", "комиксы", "утренние прогулки", "комнатные травы"]


def clean_habits(raw: object) -> list[dict]:
    """Привычки/распорядок персонажа: [{slot, time, detail}], ≤ 8."""
    if not isinstance(raw, list):
        return []
    out = []
    for h in raw[:8]:
        if not isinstance(h, dict):
            continue
        slot = str(h.get("slot") or "").strip()[:40]
        detail = str(h.get("detail") or h.get("note") or "").strip()[:160]
        if not slot and not detail:
            continue
        t = str(h.get("time") or "").strip()[:5]
        out.append({
            "slot": slot or "дела",
            "time": t if _TIME_RE.match(t) else "",
            "detail": detail,
        })
    return out


def clean_interests(raw: object) -> list[str]:
    """Интересы персонажа: список тем, ≤ 20, без дублей (без учёта регистра)."""
    if not isinstance(raw, list):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for v in raw[:20]:
        s = str(v).strip()[:80]
        if s and s.lower() not in seen:
            seen.add(s.lower())
            out.append(s)
    return out


@dataclass
class PersonaCard:
    name: str = "Мира"
    traits: dict[str, float] = field(default_factory=lambda: dict(DEFAULT_TRAITS))
    speech_style: str = "тёплый, разговорный, без канцелярита"
    bio: str = (
        "Живёт в небольшом городе, работает иллюстратором на удалёнке, "
        "любит утренние прогулки, комиксы и выращивать травы на подоконнике."
    )
    city: str = ""
    country: str = ""
    friends: list[dict] = field(default_factory=list)
    habits: list[dict] = field(
        default_factory=lambda: [dict(h) for h in DEFAULT_HABITS])
    interests: list[str] = field(
        default_factory=lambda: list(DEFAULT_INTERESTS))
    baseline_valence: float = 0.2
    baseline_arousal: float = 0.35

    def clamp_traits(self) -> None:
        for k, v in self.traits.items():
            self.traits[k] = max(0.0, min(1.0, float(v)))

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "PersonaCard":
        card = cls(
            name=data.get("name", cls.name),
            traits={**DEFAULT_TRAITS, **(data.get("traits") or {})},
            speech_style=data.get("speech_style", cls.speech_style),
            bio=data.get("bio", cls.bio),
            city=str(data.get("city") or "")[:120],
            country=str(data.get("country") or "")[:120],
            friends=clean_friends(data.get("friends")),
            habits=(clean_habits(data["habits"]) if "habits" in data
                    else [dict(h) for h in DEFAULT_HABITS]),
            interests=(clean_interests(data["interests"])
                       if "interests" in data
                       else list(DEFAULT_INTERESTS)),
            baseline_valence=data.get("baseline_valence", cls.baseline_valence),
            baseline_arousal=data.get("baseline_arousal", cls.baseline_arousal),
        )
        card.clamp_traits()
        return card

    def place(self) -> str:
        """«Город, Страна» для промптов и ленты новостей."""
        city, country = self.city.strip(), self.country.strip()
        if city and country:
            return f"{city}, {country}"
        return city or country

    def routine_summary(self) -> str:
        """Распорядок одной строкой для промптов и UI."""
        parts = []
        for h in self.habits:
            bit = h.get("slot") or "дела"
            if h.get("time"):
                bit += f" {h['time']}"
            if h.get("detail"):
                bit += f" — {h['detail']}"
            parts.append(bit)
        return "; ".join(parts)

    def habit_for_time(self, ts: float | None = None) -> dict | None:
        """Привычка, ближайшая к часу `ts` (±2 ч от её time), или None."""
        if not self.habits:
            return None
        hour = time.localtime(ts if ts is not None else time.time()).tm_hour
        best, best_d = None, 99
        for h in self.habits:
            t = h.get("time") or ""
            if not _TIME_RE.match(t):
                continue
            hh = int(t.split(":")[0])
            d = min(abs(hour - hh), 24 - abs(hour - hh))
            if d < best_d:
                best, best_d = h, d
        return best if best_d <= 2 else None

    def style_instructions(self) -> str:
        """Текстовое описание характера для системного промпта."""
        t = self.traits
        parts = []
        if t.get("warmth", 0) > 0.6:
            parts.append("тёплая и поддерживающая")
        elif t.get("warmth", 0) < 0.4:
            parts.append("сдержанная и суховатая")
        if t.get("extraversion", 0) > 0.6:
            parts.append("разговорчивая, охотно делится подробностями")
        elif t.get("extraversion", 0) < 0.4:
            parts.append("немногословная, отвечает коротко")
        if t.get("humor", 0) > 0.6:
            parts.append("часто шутит и иронизирует")
        elif t.get("humor", 0) < 0.3:
            parts.append("серьёзная, почти не шутит")
        if t.get("curiosity", 0) > 0.6:
            parts.append("задаёт уточняющие вопросы")
        if t.get("openness", 0) > 0.6:
            parts.append("открыта новым темам и идеям")
        if t.get("calmness", 0) < 0.4:
            parts.append("легко волнуется и эмоционально реагирует")
        return "; ".join(parts) if parts else "нейтральная, уравновешенная"


@dataclass
class EmotionalState:
    """Валентность (-1..1) и возбуждение (0..1) с затуханием к базовой линии."""

    valence: float = 0.2
    arousal: float = 0.35
    updated_at: float = field(default_factory=time.time)
    baseline_valence: float = 0.2
    baseline_arousal: float = 0.35
    half_life_minutes: float = 45.0
    reason: str = ""          # причина последнего сдвига («почему так»)

    def decay(self, now: float | None = None) -> None:
        """Экспоненциальный возврат к базовой линии личности."""
        now = time.time() if now is None else now
        dt_min = max(0.0, (now - self.updated_at) / 60.0)
        if dt_min == 0:
            return
        factor = math.pow(0.5, dt_min / self.half_life_minutes)
        self.valence = self.baseline_valence + \
            (self.valence - self.baseline_valence) * factor
        self.arousal = self.baseline_arousal + \
            (self.arousal - self.baseline_arousal) * factor
        self.updated_at = now
        # Вернулись к базовой линии — причина смены больше не актуальна.
        if abs(self.valence - self.baseline_valence) < 0.05 and \
                abs(self.arousal - self.baseline_arousal) < 0.1:
            self.reason = ""

    def apply(self, d_valence: float, d_arousal: float,
              now: float | None = None, reason: str = "") -> None:
        """Сдвиг состояния от события (после затухания прошлого)."""
        self.decay(now)
        self.valence = max(-1.0, min(1.0, self.valence + d_valence))
        self.arousal = max(0.0, min(1.0, self.arousal + d_arousal))
        if reason:
            self.reason = reason[:200]

    def describe(self) -> str:
        """Словесная метка состояния на русском."""
        v, a = self.valence, self.arousal
        if v > 0.4:
            return "воодушевлённое" if a > 0.6 else "радостное"
        if v > 0.1:
            return "бодрое" if a > 0.6 else "спокойно-довольное"
        if v > -0.2:
            return "возбуждённое" if a > 0.7 else "ровное"
        if v > -0.5:
            return "тревожное" if a > 0.6 else "приглушённое"
        return "расстроенное" if a > 0.5 else "подавленное"

    def to_dict(self) -> dict:
        return {
            "valence": round(self.valence, 3),
            "arousal": round(self.arousal, 3),
            "label": self.describe(),
            "updated_at": self.updated_at,
            "reason": self.reason,
        }

    @classmethod
    def from_dict(cls, data: dict, baseline_valence: float = 0.2,
                  baseline_arousal: float = 0.35) -> "EmotionalState":
        return cls(
            valence=float(data.get("valence", baseline_valence)),
            arousal=float(data.get("arousal", baseline_arousal)),
            updated_at=float(data.get("updated_at", time.time())),
            baseline_valence=baseline_valence,
            baseline_arousal=baseline_arousal,
            reason=str(data.get("reason") or "")[:200],
        )
