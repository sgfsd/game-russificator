"""Small, role-scoped UI glossary. Never applied by substring to story text or resource keys."""
from __future__ import annotations

import re
from typing import Optional

from ..core.universal import Entry, TextKind
from .glossary import match_case

# Quick-menu labels are also present in translated SDKs and non-English projects.
_QUICK = {
    "q.save": "Б.Сохр.", "q.load": "Б.Загр.", "qsave": "Б.Сохр.", "qload": "Б.Загр.",
    "prefs": "Настр.", "quick save": "Быстрое сохранение", "quick load": "Быстрая загрузка",
}
_UI = {
    "pt": {
        "iniciar": "Начать", "carregar": "Загрузить", "salvar": "Сохранить", "continuar": "Продолжить",
        "preferências": "Настройки", "configurações": "Настройки", "ajuda": "Помощь",
        "voltar": "Назад", "sobre": "Об игре", "créditos": "Авторы", "sair": "Выйти",
        "pular": "Пропуск", "histórico": "История", "menu principal": "Главное меню",
    },
    "en": {
        "pause menu": "Меню паузы", "playtime": "Время игры", "total playtime": "Всего в игре",
        "quit run": "Завершить забег", "restart run": "Начать забег заново", "new run": "Новый забег",
        "upgrades": "Улучшения", "perks": "Бонусы", "ai perks": "Бонусы ИИ",
        "game controller": "Геймпад", "set up a game controller": "Настроить геймпад",
        "test controller": "Проверить геймпад", "controller settings": "Геймпад", "master volume": "Общая громкость",
        "ambience": "Фон", "master": "Общая", "a game by": "Игра от",
        "now playing": "Сейчас играет", "sfx": "Звуки",
        "pause": "Пауза", "arrow keys": "Стрелки", "voice volume": "Громкость голоса",
        "press kit": "Пресс-кит", "wishlist": "Желаемое", "full game": "Вся игра",
        "effects": "Эффекты", "reduced effects": "Меньше эффектов",
    },
}
_CHOICE = {"en": {"accept": "Принять", "reject": "Отклонить", "decline": "Отказаться"},
           "pt": {"ir": "Идти", "sim": "Да", "não": "Нет", "aceitar": "Принять", "recusar": "Отказаться"}}
_PRESS = re.compile(r"press (space(?:bar)?|enter|return|any key) to (start(?: (?:the )?game)?|continue)([!.]?)", re.I)
_SOUND = re.compile(r"(mute|unmute)(:\s*[a-z0-9])", re.I)
_RUN = re.compile(r"(level up|survive) (\d+) (times?|minutes?|seconds?) in (?:a|one) run([!.]?)", re.I)


def _control(text: str) -> Optional[str]:
    m = _PRESS.fullmatch(text)
    if m:
        key = {"space": "ПРОБЕЛ", "spacebar": "ПРОБЕЛ", "any key": "Любая клавиша"}.get(
            m[1].lower(), m[1].upper())
        return key + " — " + ("начать игру" if m[2].lower().startswith("start") else "продолжить") + m[3]
    m = re.fullmatch(r"press ([a-z0-9]|f\d{1,2}|enter|space(?:bar)?) to (unmute|mute|start (?:the )?next level|replay (?:the )?game)([!.]?)", text, re.I)
    if m:
        key = "ПРОБЕЛ" if m[1].casefold().startswith("space") else m[1].upper()
        action = {"mute": "выкл. звук", "unmute": "вкл. звук", "start": "следующий уровень",
                  "replay": "играть снова"}[m[2].lower().split()[0]]
        return key + " — " + action + m[3]
    m = re.fullmatch(r"move (?:the )?(left|right) hand with", text, re.I)
    if m:
        return "Левая рука:" if m[1].lower() == "left" else "Правая рука:"
    m = _SOUND.fullmatch(text)
    if m:
        return ("Без звука" if m[1].lower() == "mute" else "Вкл. звук") + m[2]
    return None


_PAUSE_PROMPT = re.compile(
    r"(?:you are|(?:the )?game is) (?:currently )?(<color=[#\w]+>)?paused(?(1)(</color>))\."
    r"([ \t]+|\r?\n)(?:would you like|do you want) to (<color=[#\w]+>)?(quit|exit|resume|continue)(?(4)(</color>))\?",
    re.I,
)


def _pause_prompt(text: str) -> Optional[str]:
    m = _PAUSE_PROMPT.fullmatch(text)
    if not m:
        return None
    state, end, gap, begin, verb, close = m.groups("")
    action = "выйти" if verb.lower() in ("quit", "exit") else "продолжить"
    return f"Игра {state}приостановлена{end}.{gap}Хотите {begin}{action}{close}?"


def _short_control(text: str) -> Optional[str]:
    # A one-key binding leaves little room in a toolbar. Preserve the
    # actual key (including F-keys) and its separator.
    m = re.fullmatch(r"(undo|hide)(:[ \t]*)([A-Za-z0-9]|F(?:[1-9]|1\d|2[0-4]))", text, re.I)
    if m:
        return {"undo": "Отм.", "hide": "Скр."}[m[1].lower()] + m[2] + m[3]
    m = re.fullmatch(r"(ENTER|RETURN|ESC|TAB|SPACE) (SET|SELECT|CONFIRM|CANCEL|BACK|ACCEPT)", text)
    if m:
        label = {"SET": "ВЫБОР", "SELECT": "ВЫБОР", "CONFIRM": "ОК", "ACCEPT": "ПРИНЯТЬ",
                 "CANCEL": "ОТМЕНА", "BACK": "НАЗАД"}[m[2]]
        return ("ПРОБЕЛ" if m[1] == "SPACE" else m[1]) + " — " + label
    # Never let the model swallow the state of a known option. Preserve
    # whitespace because a second column may be aligned manually.
    m = re.fullmatch(r"([A-Za-z ]+?)(:[ \t]*|[ \t]+)(on|off)", text, re.I)
    if m:
        label = _UI["en"].get(m[1].lower())
        if label:
            return label + m[2] + ("Вкл." if m[3].lower() == "on" else "Выкл.")
    return None


def _label(text: str, language: str) -> Optional[str]:
    if language == "en":
        m = re.fullmatch(r"(demo)(\s+[vV]?\d+(?:\.\d+){1,3}[vV]?)", text, re.I)
        if m:
            return match_case("Демо", m[1]) + m[2]
        control = _short_control(text)
        if control:
            return control
        m = _RUN.fullmatch(text)
        if m:
            if m[1].lower() == "level up" and m[3].lower().startswith("time"):
                return f"Повысить уровень {m[2]} р. за забег{m[4]}"
            if m[1].lower() == "survive" and not m[3].lower().startswith("time"):
                unit = "мин" if m[3].lower().startswith("min") else "с"
                return f"Продержаться {m[2]} {unit} за забег{m[4]}"
    # A timer or counter after a colon remains byte-for-byte identical, including the placeholder.
    m = re.fullmatch(r"([^:\n]+)(:\s*(?:\{\d+\}|\[\w+\]|%[ds])?)?", text)
    if not m:
        return None
    key = m[1].casefold()
    label = _QUICK.get(key) or _UI.get(language, {}).get(key)
    if label:
        return match_case(label, m[1]) + (m[2] or "")
    return None


def interface_translation(entry: Entry, language: str) -> Optional[str]:
    """Only use a context we actually have. OTHER accepts self-contained control hints."""
    if entry.kind not in (TextKind.UI, TextKind.SYSTEM, TextKind.CHOICE, TextKind.OTHER):
        return None
    core = entry.source.strip()
    if language == "en" and entry.kind in (TextKind.UI, TextKind.SYSTEM) and len(core) <= 160:
        pause = _pause_prompt(core)
        if pause:
            return entry.source.replace(core, pause, 1)
    if not core or len(core) > 100:
        return None
    result = None
    if entry.kind in (TextKind.UI, TextKind.SYSTEM, TextKind.CHOICE):
        result = _CHOICE.get(language, {}).get(core.casefold())
        if entry.kind != TextKind.CHOICE and not result:
            if language == "en":
                role = entry.notes.get("ui_role")
                if role == "limit" and core == "MAX":
                    result = "МАКС."
                elif role == "credit_role":
                    result = {"art": "Арт", "graphics": "Графика", "music": "Музыка",
                              "audio": "Звук", "code": "Код", "programming": "Программирование",
                              "design": "Дизайн"}.get(core.casefold())
                # A named jam is an event title. Keep it and the optional date as a unit.
                m = re.fullmatch(r"(?i:made for (?:the )?)([A-Z][\w '&.-]+ Game Jam(?: \d{4})?)(\r?\n[0-9 ./–—-]+)?", core)
                if m:
                    result = "Для " + m[1] + (m[2] or "")
            result = result or _label(core, language)
    if language == "en" and not result:
        result = _control(core)
    if not result:
        return None
    if core.isupper():
        result = result.upper()
    return entry.source.replace(core, result, 1)
