"""Способ 3: облачная нейросеть по API-ключу пользователя.

Любой OpenAI-совместимый провайдер: достаточно адреса API, ключа и имени
модели. Для популярных провайдеров есть пресеты. Названия моделей меняются
каждые несколько месяцев, поэтому зашитые значения — только стартовые:
кнопка «Обновить список» спрашивает у провайдера актуальные модели, а
:func:`recommend` выбирает из них подходящую для перевода (быструю и
дешёвую). Запросы идут напрямую к провайдеру, без посредников.
"""

from __future__ import annotations

import base64
import logging
import re
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from .. import net
from .base import TranslatorError
from .llm import ChatClient, LLMTranslator, region_blocked, region_message

log = logging.getLogger("russificator.cloud")


@dataclass
class Provider:
    id: str
    title: str
    base_url: str
    default_model: str
    key_url: str = ""
    note: str = ""
    needs_key: bool = True
    headers: Dict[str, str] = field(default_factory=dict)
    #: модели, которые стоит предложить первыми (подстроки, по приоритету)
    prefer: List[str] = field(default_factory=list)
    #: как называется ключ у провайдера (подпись поля в окне)
    key_label: str = "API-ключ"


PROVIDERS: Dict[str, Provider] = {p.id: p for p in [
    Provider("deepseek", "DeepSeek", "https://api.deepseek.com/v1", "deepseek-chat",
             "https://platform.deepseek.com/api_keys",
             "Дешёвый и очень хорошо знает русский. Оплата картой.",
             prefer=["deepseek-chat", "flash", "deepseek-v"]),
    Provider("gigachat", "GigaChat (Сбер)", "https://api.giga.chat/v1", "GigaChat-2-Max",
             "https://developers.sber.ru/studio/workspaces/my-space/get/gigachat-api",
             "Российская нейросеть, работает без VPN, у физлиц есть бесплатный лимит токенов. "
             "Вставьте «Ключ авторизации» из личного кабинета GigaChat API. Кончился лимит модели Max — "
             "выберите GigaChat-2 (у неё лимит больше всех).",
             prefer=["GigaChat-2-Max", "GigaChat-Max", "GigaChat-2-Pro", "GigaChat-Pro", "GigaChat-2", "GigaChat"],
             key_label="Ключ авторизации"),
    Provider("openrouter", "OpenRouter", "https://openrouter.ai/api/v1", "deepseek/deepseek-v4.1-flash",
             "https://openrouter.ai/settings/keys",
             "Сотни моделей по одному ключу, есть бесплатные (с пометкой :free).",
             headers={"X-Title": "Game Russificator"},
             prefer=["deepseek/deepseek-v4", "google/gemini-3", "flash", "deepseek/", ":free"]),
    Provider("gemini", "Google Gemini", "https://generativelanguage.googleapis.com/v1beta/openai",
             "gemini-flash-latest", "https://aistudio.google.com/apikey",
             "Есть бесплатный лимит запросов в день. Из России — только через VPN.",
             prefer=["gemini-flash-latest", "flash-lite", "flash"]),
    Provider("openai", "OpenAI", "https://api.openai.com/v1", "gpt-6-luna",
             "https://platform.openai.com/api-keys", "Из России — только через VPN.",
             prefer=["luna", "mini", "gpt-"]),
    Provider("anthropic", "Anthropic Claude", "https://api.anthropic.com/v1", "claude-haiku-4-5",
             "https://console.anthropic.com/settings/keys",
             "Отличное качество литературного перевода. Из России — только через VPN.",
             prefer=["haiku", "sonnet"]),
    Provider("mistral", "Mistral", "https://api.mistral.ai/v1", "mistral-small-latest",
             "https://console.mistral.ai/api-keys", "",
             prefer=["mistral-small-latest", "mistral-medium-latest", "small", "medium"]),
    Provider("ollama", "Ollama (свой ПК)", "http://localhost:11434/v1", "",
             "https://ollama.com", "Уже установленный Ollama на этом компьютере.", needs_key=False),
    Provider("lmstudio", "LM Studio (свой ПК)", "http://localhost:1234/v1", "",
             "https://lmstudio.ai", "Запустите сервер в LM Studio (вкладка Developer).", needs_key=False),
    Provider("custom", "Другой провайдер", "", "", "",
             "Любой OpenAI-совместимый API: укажите адрес (…/v1), ключ и модель.", needs_key=False),
]}

#: модели не для текста (эмбеддинги, речь, картинки, видео) — в списке их нет совсем
_NOT_CHAT = re.compile(r"embed|whisper|tts|speech|audio|image|dall-e|moderation|rerank|realtime|"
                       r"transcri|sora|veo|imagen|lyria", re.I)
#: текстовые, но заточенные под другое (код, поиск, распознавание, фильтры) — в конце списка, но
#: выбрать их можно: «qwen2.5-coder» в LM Studio переводит, и прятать его нельзя (было: из
#: четырёх моделей LM Studio выбрать давало только две)
_OTHER_JOB = re.compile(r"ocr|search|computer-use|guard|codestral|coder|-code|vision-exp", re.I)
_SLOW = re.compile(r"reasoner|thinking|-r1|\bo\d|pro-preview|deep-research", re.I)


def recommend(provider_id: str, models: List[str]) -> List[str]:
    """Отсортировать модели провайдера: сначала подходящие для перевода."""
    p = PROVIDERS.get(provider_id)
    chat = [m for m in models if not _NOT_CHAT.search(m)]

    def score(m: str) -> tuple:
        pref = len(p.prefer) if p else 0
        if p:
            for i, needle in enumerate(p.prefer):
                if needle in m:
                    pref = i
                    break
        dated = bool(re.search(r"\d{4}-?\d{2}-?\d{2}|-\d{4}$|preview|exp", m))
        return (bool(_OTHER_JOB.search(m)), pref, bool(_SLOW.search(m)), dated, -_version(m), m)

    return sorted(chat, key=score)


def _version(model: str) -> float:
    m = re.search(r"(\d+(?:\.\d+)?)", model)
    try:
        return float(m.group(1)) if m else 0.0
    except ValueError:
        return 0.0


class GigaChatClient(ChatClient):
    """GigaChat (Сбер): ключ — не токен запросов. «Ключ авторизации» из личного кабинета (Base64 от
    «Client ID:Client Secret») меняется по OAuth на токен доступа на 30 минут, токен обновляется сам.
    Режима JSON у GigaChat нет — ответ разбирается из текста, как у провайдеров без него."""

    OAUTH_URL = "https://ngw.devices.sberbank.ru:9443/api/v2/oauth"
    #: физлица — PERS; ключ проекта компании работает только со своей областью доступа
    SCOPES = ("GIGACHAT_API_PERS", "GIGACHAT_API_B2B", "GIGACHAT_API_CORP")

    def __init__(self, base_url: str, api_key: str = "", model: str = "", **kw):
        super().__init__(base_url, api_key=auth_key(api_key), model=model, **kw)
        self.json_mode = False
        self._token = ""
        self._expires = 0.0
        self._scope = ""
        self._auth_lock = threading.Lock()

    def _headers(self) -> Dict[str, str]:
        h = dict(self.headers)
        h["Authorization"] = f"Bearer {self.access_token()}"
        return h

    def access_token(self, force: bool = False) -> str:
        with self._auth_lock:
            if not force and self._token and time.time() < self._expires - 60:
                return self._token
            if not self.api_key:
                raise TranslatorError("Не указан ключ авторизации GigaChat. Получить его: " + PROVIDERS["gigachat"].key_url)
            last: Optional[net.NetError] = None
            for scope in ([self._scope] if self._scope else list(self.SCOPES)):
                try:
                    data = net.post_form(self.OAUTH_URL, {"scope": scope}, timeout=30, headers={
                        "Authorization": f"Basic {self.api_key}", "RqUID": str(uuid.uuid4())})
                except net.NetError as exc:
                    last = exc
                    if exc.status == 400 and "scope" in (exc.body or str(exc)).lower():
                        continue                    # ключ проекта компании — пробуем следующую область
                    if exc.status in (400, 401, 403):
                        raise TranslatorError("Ключ авторизации GigaChat не подходит. Скопируйте «Ключ "
                                              "авторизации» из личного кабинета GigaChat API целиком "
                                              f"({exc}).") from None
                    raise TranslatorError(f"GigaChat не выдал доступ: {exc}", fatal=exc.status == 0) from None
                token = str((data or {}).get("access_token") or "") if isinstance(data, dict) else ""
                if not token:
                    raise TranslatorError(f"GigaChat не выдал доступ: неожиданный ответ {str(data)[:200]}")
                expires = (data or {}).get("expires_at") or 0
                try:
                    expires = float(expires)
                except (TypeError, ValueError):
                    expires = 0.0
                if expires > 1e11:                   # миллисекунды
                    expires /= 1000.0
                self._token, self._scope = token, scope
                self._expires = expires or time.time() + 25 * 60
                return token
            raise TranslatorError(f"Ключ авторизации GigaChat не подходит ни к одной области доступа ({last}).")

    def _classify(self, exc: net.NetError, attempt: int) -> None:
        if exc.status == 401 and attempt == 0:
            self.access_token(force=True)           # токен истёк раньше срока — новый, и запрос повторится
            return                                  # (второй отказ подряд — уже ключ: ошибка ниже)
        if exc.status == 402 or (exc.status == 403 and "quota" in (exc.body or "").lower()):
            raise TranslatorError(f"Закончился лимит токенов модели «{self.model}» в GigaChat. Выберите другую "
                                  "модель (у GigaChat-2 бесплатный лимит больше всех) или купите пакет в "
                                  f"личном кабинете ({exc}).") from None
        super()._classify(exc, attempt)


def auth_key(raw: str) -> str:
    """Ключ авторизации GigaChat как его вставили: целиком, с «Basic » или парой «Client ID:Client Secret»."""
    key = (raw or "").strip()
    if key.lower().startswith("basic "):
        key = key[6:].strip()
    if ":" in key:                                   # в Base64 двоеточия нет — значит, это пара ID и секрета
        key = base64.b64encode(key.encode("utf-8")).decode("ascii")
    return key


def make_client(provider_id: str, api_key: str, base_url: str = "", model: str = "") -> ChatClient:
    p = PROVIDERS.get(provider_id, PROVIDERS["custom"])
    url = (base_url or p.base_url).strip()
    cls = GigaChatClient if provider_id == "gigachat" else ChatClient
    return cls(url, api_key=api_key, model=(model or p.default_model).strip(), headers=p.headers)


def list_models(provider_id: str, api_key: str, base_url: str = "") -> List[str]:
    """Актуальные модели провайдера, подходящие сверху."""
    try:
        return recommend(provider_id, make_client(provider_id, api_key, base_url).list_models())
    except net.NetError as exc:
        if region_blocked(exc):
            raise TranslatorError(region_message(exc)) from None
        raise


class CloudTranslator(LLMTranslator):
    def __init__(self, provider_id: str, api_key: str, base_url: str = "", model: str = "",
                 parallel: int = 4, game_title: str = ""):
        p = PROVIDERS.get(provider_id, PROVIDERS["custom"])
        client = make_client(provider_id, api_key, base_url, model)
        if not client.base_url:
            raise TranslatorError("Не указан адрес API провайдера.")
        if not client.model or client.model == "local":
            raise TranslatorError("Не указано имя модели — выберите её из списка.")
        if p.needs_key and not client.api_key:
            raise TranslatorError(f"Не указан API-ключ {p.title}. Получить ключ: {p.key_url}")
        local = provider_id in ("ollama", "lmstudio") or "localhost" in client.base_url \
            or "127.0.0.1" in client.base_url
        client.local = local
        if local:
            # своя модель на ПК (LM Studio, Ollama): большая или «думающая» модель отвечает на батч минутами
            client.timeout = max(client.timeout, 900)
        if provider_id == "gigachat":
            parallel = 1            # у физлиц GigaChat отвечает на один запрос за раз, второй — ошибка 429
        # Ollama по умолчанию даёт модели окно в 4096 токенов и молча отрезает начало длинного запроса —
        # вместе с инструкцией: модель «работает, но не отвечает» переводом. Батч поменьше в окно влезает
        ollama = provider_id == "ollama" or ":11434" in client.base_url
        super().__init__(client, cache_id=f"llm:{client.model}", title=f"{p.title}: {client.model}",
                         parallel=1 if local else parallel,
                         max_batch_items=10 if ollama else 20 if local else 30,
                         max_batch_chars=1000 if ollama else 2000 if local else 3500,
                         game_title=game_title)

    @staticmethod
    def provider(provider_id: str) -> Optional[Provider]:
        return PROVIDERS.get(provider_id)
