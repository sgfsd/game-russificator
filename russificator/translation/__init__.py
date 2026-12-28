"""Слой перевода: три способа перевести игру.

  1. ``machine`` — машинный переводчик офлайн: нейросеть-переводчик Hy-MT2 (33 языка) или мгновенный
     OPUS-MT (только с английского) — настройка ``machine_model``;
  2. ``local``   — нейросеть Gemma 4 на своём компьютере (мощные ПК);
  3. ``cloud``   — облачная нейросеть по API-ключу (любой провайдер).
"""

from __future__ import annotations

from typing import Any, Dict

from .base import Translator, TranslatorError

#: автор программы — вопросы, ошибки, помощь с играми
AUTHOR_TELEGRAM = "TRAPYCHINO"
AUTHOR_CONTACT = f"https://t.me/{AUTHOR_TELEGRAM}"

MODES = ("machine", "local", "cloud")

#: машинные переводчики (настройка ``machine_model``; "" — выбрать самому)
OPUS = "opus"
HYMT = "hymt2-1.8b"


def machine_engine(options: Dict[str, Any], lang: str = "en") -> str:
    """Какой машинный переводчик работает: :data:`HYMT` или :data:`OPUS`.

    Игру не на английском переводит только Hy-MT2. Выбор в настройках — как выбран; без выбора — уже
    скачанный (OPUS-MT у тех, кто переводил им раньше, — без неожиданной загрузки на гигабайт), а на
    новом ПК — Hy-MT2: он заметно точнее и даже без видеокарты переводит строку примерно за секунду."""
    from . import hymt, machine
    if lang != "en":
        return HYMT
    choice = str(options.get("machine_model") or "")
    if choice in (OPUS, HYMT):
        return choice
    if hymt.installed():
        return HYMT
    if machine.is_installed():
        return OPUS
    return HYMT


def create_translator(mode: str, options: Dict[str, Any], game_title: str = "") -> Translator:
    """Создать переводчик по способу и настройкам (без скачиваний — это в prepare)."""
    if mode == "machine":
        if machine_engine(options, str(options.get("source_lang") or "en")) == HYMT:
            from .hymt import HyMTTranslator
            return HyMTTranslator(use_gpu=bool(options.get("local_gpu", True)),
                                  threads=int(options.get("threads") or 0))
        from .machine import MachineTranslator
        return MachineTranslator(threads=int(options.get("threads") or 0))
    if mode == "local":
        from .local_llm import LocalTranslator
        return LocalTranslator(preset_id=options.get("local_model", ""),
                               use_gpu=bool(options.get("local_gpu", True)),
                               threads=int(options.get("threads") or 0),
                               custom_model=options.get("local_custom_model", ""),
                               game_title=game_title, fit_vram=bool(options.get("local_fit_vram")))
    if mode == "cloud":
        from .cloud import CloudTranslator
        return CloudTranslator(options.get("cloud_provider", "custom"), options.get("api_key", ""),
                               base_url=options.get("cloud_base_url", ""), model=options.get("cloud_model", ""),
                               parallel=int(options.get("cloud_parallel") or 4), game_title=game_title)
    raise TranslatorError(f"Неизвестный способ перевода: {mode}")
