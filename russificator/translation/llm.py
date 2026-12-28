"""Перевод нейросетью через OpenAI-совместимый API (общая часть способов 2 и 3).

Один и тот же клиент работает с локальным llama.cpp-сервером (способ 2)
и с любым облачным провайдером (способ 3): DeepSeek, OpenRouter, Gemini,
OpenAI, Anthropic, Mistral, Ollama, LM Studio...

Надёжность:
  * ошибки делятся на фатальные (неверный ключ, нет денег, нет модели —
    русификация сразу останавливается с понятным сообщением) и временные
    (лимит запросов, сбой сети/сервера — повтор с паузой);
  * если модель вернула битый/обрезанный JSON, батч делится пополам и
    переводится по частям — вплоть до одной строки;
  * провайдерам без JSON-режима запрос повторяется без него.
"""

from __future__ import annotations

import logging
import random
import re
import threading
import time
from dataclasses import replace
from typing import Any, Dict, List, Optional, Tuple

from .. import net
from ..core.universal import Entry
from . import markup, runs
from .base import StatusFn, Translator, TranslatorError, _noop
from .lang import display_width
from .prompt import build_user_message, parse_partial, parse_reply, shorten_prompt, system_prompt

log = logging.getLogger("russificator.llm")


class _BadReply(Exception):
    """Ответ не разобрать/обрезан — батч нужно поделить."""


class _Empty(_BadReply):
    """Пустой ответ; ``reasoning`` — модель при этом рассуждала."""

    def __init__(self, reasoning: bool):
        super().__init__("пустой ответ")
        self.reasoning = reasoning


class _Cut(_BadReply):
    """Ответ обрезан по лимиту длины: ``visible`` — что модель успела написать после рассуждения
    (из него берутся уже готовые строки), ``reasoning`` — модель рассуждала перед ответом."""

    def __init__(self, visible: str, reasoning: bool):
        super().__init__("ответ обрезан по длине")
        self.visible = visible
        self.reasoning = reasoning


#: сколько токенов добавить на рассуждение модели («думающие» Qwen, DeepSeek-R1 в LM Studio, Ollama):
#: лимит ответа локальной модели считается по длине строк — рассуждение съедало его целиком, и ответ
#: обрывался раньше перевода
REASONING_TOKENS = 6144


class ChatClient:
    """Минимальный клиент OpenAI-совместимого /chat/completions."""

    def __init__(self, base_url: str, api_key: str = "", model: str = "", timeout: float = 300,
                 extra: Optional[Dict[str, Any]] = None, headers: Optional[Dict[str, str]] = None,
                 max_retries: int = 6, local: bool = False):
        self.base_url = base_url.rstrip("/")
        self.api_key = (api_key or "").strip()
        self.model = model
        self.timeout = timeout
        self.extra = extra or {}
        self.headers = headers or {}
        self.max_retries = max_retries
        self.local = local
        self.json_mode: Optional[bool] = True
        #: модель рассуждает перед ответом — лимит длины ответа получает запас :data:`REASONING_TOKENS`
        self.reasoning = False
        self._lock = threading.Lock()

    def _headers(self) -> Dict[str, str]:
        h = dict(self.headers)
        if self.api_key:
            h["Authorization"] = f"Bearer {self.api_key}"
        return h

    def list_models(self) -> List[str]:
        data = net.get_json(f"{self.base_url}/models", headers=self._headers(), timeout=20)
        items = data.get("data", data.get("models", [])) if isinstance(data, dict) else data
        ids = []
        for m in items or []:
            mid = m.get("id") or m.get("name") if isinstance(m, dict) else str(m)
            if mid:
                ids.append(str(mid).removeprefix("models/"))
        return sorted(set(ids))

    def chat(self, system: str, user: str, temperature: float = 0.2,
             max_tokens: Optional[int] = None, want_json: bool = True) -> str:
        attempt = 0
        grown = 0
        if max_tokens and self.reasoning:
            max_tokens += REASONING_TOKENS
        while True:
            payload: Dict[str, Any] = {
                "model": self.model or "local",
                "messages": [{"role": "system", "content": system},
                             {"role": "user", "content": user}],
                "temperature": temperature,
            }
            if max_tokens:
                payload["max_tokens"] = max_tokens
            if want_json and self.json_mode:
                payload["response_format"] = {"type": "json_object"}
            payload.update(self.extra)
            try:
                data = net.post_json(f"{self.base_url}/chat/completions", payload,
                                     headers=self._headers(), timeout=self.timeout)
            except net.NetError as exc:
                self._classify(exc, attempt)  # бросает фатальные ошибки
                if exc.status == 400 and want_json and self.json_mode and _mentions_json(exc):
                    with self._lock:
                        self.json_mode = False  # провайдер не умеет JSON-режим — живём без него
                    continue
                attempt += 1
                if attempt > self.max_retries:
                    raise TranslatorError(f"Сервер перевода не отвечает: {exc}",
                                          fatal=self.local or exc.status == 0) from None
                time.sleep(_backoff(attempt, exc))
                continue
            try:
                content, reasoning = _content(data)
            except _Empty as empty:
                # «думающая» модель в JSON-режиме (DeepSeek R1, Qwen3 в Ollama): грамматика JSON не даёт ей
                # ни подумать, ни ответить — тот же запрос без JSON-режима, ответ разбирается из текста
                if empty.reasoning and want_json and self.json_mode:
                    log.info("Модель рассуждает и молчит в JSON-режиме — запросы дальше без него")
                    with self._lock:
                        self.json_mode = False
                    self.reasoning = True
                    continue
                raise
            except _Cut as cut:
                # рассуждение съело лимит: тот же запрос с запасом (дважды), дальше — как обрезанный ответ
                if cut.reasoning and max_tokens and grown < 2 and not cut.visible.strip():
                    if not self.reasoning:
                        log.info("Модель рассуждает перед ответом — лимит ответа увеличен")
                    self.reasoning = True
                    max_tokens += REASONING_TOKENS * (grown + 1)
                    grown += 1
                    continue
                raise
            if reasoning and not self.reasoning:
                log.info("Модель рассуждает перед ответом — лимит ответа увеличен")
                self.reasoning = True
            return content

    def _classify(self, exc: net.NetError, attempt: int) -> None:
        s, body = exc.status, (exc.body or str(exc)).lower()
        if region_blocked(exc):
            raise TranslatorError(region_message(exc)) from None
        if s in (401, 403):
            raise TranslatorError("Ключ API не подходит или у него нет доступа к модели "
                                  f"({exc}). Проверьте ключ и адрес API.") from None
        money = ("insufficient_quota", "insufficient balance", "insufficient funds", "insufficient credits",
                 "exceeded your current quota", "billing", "requires more credits", "payment required")
        if s == 402 or (s in (400, 403, 429) and any(m in body for m in money)):
            raise TranslatorError(f"На счёте провайдера закончились деньги или квота ({exc}).") from None
        if s == 404 or (s == 400 and "model" in body and ("not found" in body or "does not exist" in body
                                                          or "invalid model" in body)):
            raise TranslatorError(f"Модель «{self.model}» не найдена у провайдера или неверный адрес API "
                                  f"({exc}). Нажмите «Обновить список моделей».") from None
        if s == 400 and not _mentions_json(exc):
            raise TranslatorError(f"Провайдер отклонил запрос: {exc}", fatal=False) from None


#: провайдер не работает в стране пользователя (Gemini, OpenAI, Claude из России). Раньше это
#: выглядело как «ключ не подходит» (403) или как отказ в одном запросе (400) — перевод шёл дальше,
#: проваливая строку за строкой
_REGION = ("location is not supported", "unsupported_country", "country, region, or territory",
           "not available in your country", "not available in your region", "unsupported region")


def region_blocked(exc: net.NetError) -> bool:
    body = (exc.body or str(exc)).lower()
    if exc.status == 403 and "request not allowed" in body:     # так отвечает Anthropic
        return True
    return exc.status in (400, 403, 451) and any(m in body for m in _REGION)


def region_message(exc: net.NetError) -> str:
    return (f"Провайдер не работает из вашей страны ({exc}). Включите VPN или выберите DeepSeek "
            "либо нейросеть на своём ПК.")


def _mentions_json(exc: net.NetError) -> bool:
    body = (exc.body or str(exc)).lower()
    return "response_format" in body or "json" in body


def _backoff(attempt: int, exc: net.NetError) -> float:
    base = 5.0 if exc.status == 429 else 2.0
    return min(60.0, base * (2 ** (attempt - 1))) * (0.8 + random.random() * 0.4)


#: рассуждение в тексте ответа: закрытое и оборванное лимитом
_THINK_DONE = re.compile(r"<think>.*?</think>", re.S)
_THINK_OPEN = re.compile(r"<think>.*\Z", re.S)


def _content(data: Any) -> Tuple[str, bool]:
    """(текст ответа без рассуждения, рассуждала ли модель)."""
    try:
        choice = data["choices"][0]
    except (KeyError, IndexError, TypeError):
        raise _BadReply(f"неожиданный ответ сервера: {str(data)[:200]}") from None
    msg = choice.get("message") or {}
    content = msg.get("content")
    if isinstance(content, list):
        content = "".join(p.get("text", "") for p in content if isinstance(p, dict))
    content = content if isinstance(content, str) else ""
    # рассуждение приходит отдельным полем (LM Studio, DeepSeek, OpenRouter) или тегом <think> в тексте
    thought = msg.get("reasoning_content") or msg.get("reasoning") or ""
    usage = (data.get("usage") or {}) if isinstance(data, dict) else {}
    details = usage.get("completion_tokens_details") or {} if isinstance(usage, dict) else {}
    reasoning = bool(thought) or "<think>" in content or bool(
        isinstance(details, dict) and details.get("reasoning_tokens"))
    visible = _THINK_OPEN.sub("", _THINK_DONE.sub("", content))
    if choice.get("finish_reason") == "length":
        raise _Cut(visible, reasoning)
    if choice.get("finish_reason") in ("blacklist", "content_filter"):
        # фильтр тем провайдера (GigaChat отвечает заготовкой «Что-то в вашем вопросе меня смущает…»):
        # это не перевод — батч делится, а строка, которую модель так и не взяла, уходит запасному
        raise _BadReply("модель отказалась отвечать (фильтр тем провайдера)")
    if not visible.strip() and isinstance(thought, str):
        # ответ целиком оказался в поле рассуждения (так бывает у Ollama с ограниченным форматом ответа):
        # последний JSON-объект рассуждения и есть ответ
        found = _LAST_JSON.findall(thought)
        if found:
            visible = found[-1]
    if not visible.strip():
        raise _Empty(reasoning)
    return visible, reasoning


#: JSON-объект без вложенных объектов в тексте рассуждения: {"1": "…", "2": "…"}
_LAST_JSON = re.compile(r"\{\s*\"[^{}]*\}", re.S)


class LLMTranslator(Translator):
    """Переводчик на нейросети: батчи с контекстом, JSON-ответ, самовосстановление."""

    context_aware = True

    def __init__(self, client: ChatClient, cache_id: str, title: str, parallel: int = 1,
                 max_batch_items: int = 25, max_batch_chars: int = 2500, game_title: str = ""):
        self.client = client
        self.cache_id = cache_id
        self.title = title
        self.parallel = max(1, parallel)
        self.max_batch_items = max_batch_items
        self.max_batch_chars = max_batch_chars
        self.game_title = game_title

    def prepare(self, status: StatusFn = _noop, cancel: Optional[threading.Event] = None) -> None:
        status("Проверка подключения к нейросети…", None)
        try:
            reply = self.client.chat("Translate to Russian. Reply with JSON {\"1\": translation}.",
                                     '{"items": [{"id": "1", "text": "Hello!"}]}', max_tokens=64)
        except _BadReply as exc:
            raise TranslatorError(f"Нейросеть отвечает некорректно: {exc}") from None
        if not reply.strip():
            raise TranslatorError("Нейросеть вернула пустой ответ.")
        status("Нейросеть отвечает", 1.0)

    def _max_tokens(self, entries: List[Entry]) -> Optional[int]:
        if not self.client.local:
            return None
        chars = sum(display_width(e.source) for e in entries)     # иероглиф по-русски — два-три знака
        return min(8192, int(chars * 1.2) + 40 * len(entries) + 200)

    def translate(self, entries: List[Entry], glossary: Dict[str, str]) -> Dict[str, str]:
        if not entries:
            return {}
        # выкрики «HAAAAAAAAAAAH» — со сжатыми сериями букв (иначе модель зацикливается, см. runs);
        # коды цвета игры «[4текст]» — тегами «<c4>текст</c4>» (скобки модель оставляет английскими)
        lengths, tagged = {}, set()
        sent = []
        for e in entries:
            src, n = runs.squeeze(e.source)
            src, as_tags = markup.codes_as_tags(src)
            if n:
                lengths[e.id] = n
            if as_tags:
                tagged.add(e.id)
            if src != e.source:
                e = replace(e, source=src)
            sent.append(e)
        out = self._translate(sent, glossary)
        for k, v in out.items():
            if k in tagged:
                v = markup.tags_as_codes(v)
            if k in lengths:
                v = runs.expand(v, lengths[k])
            out[k] = v
        return out

    def _translate(self, entries: List[Entry], glossary: Dict[str, str]) -> Dict[str, str]:
        if not entries:
            return {}
        user, ids = build_user_message(entries, glossary, self.game_title)
        try:
            raw = self.client.chat(system_prompt(self.source_lang), user, max_tokens=self._max_tokens(entries))
            parsed = parse_reply(raw)
        except (_BadReply, ValueError) as exc:
            # обрезанный ответ (модель зациклилась на одной строке): готовые строки до обрыва — в дело,
            # заново переводятся только остальные
            done = {ids[k]: v for k, v in parse_partial(exc.visible).items() if k in ids} \
                if isinstance(exc, _Cut) else {}
            rest = [e for e in entries if e.id not in done]
            if done and not rest:
                return done
            if done and rest:
                log.info("Ответ обрезан: %d строк из %d готовы, остальные — заново", len(done), len(entries))
                done.update(self._translate(rest, glossary))
                return done
            if len(entries) == 1:
                log.warning("Строка %s не переведена: %s", entries[0].id, exc)
                return {}
            mid = len(entries) // 2
            log.info("Батч из %d строк не разобран (%s) — делим пополам", len(entries), exc)
            out = self._translate(entries[:mid], glossary)
            out.update(self._translate(entries[mid:], glossary))
            return out
        result = {ids[k]: v for k, v in parsed.items() if k in ids}
        missing = [e for e in entries if e.id not in result]
        if missing and len(missing) < len(entries):
            result.update(self._translate(missing, glossary))  # модель пропустила часть строк
        return result

    def retry_markup(self, entry: Entry, glossary: Dict[str, str], lost: List[str]) -> Optional[str]:
        """Повторить строку, в переводе которой потерялась разметка.

        Вставки заменяются простыми маркерами @0, @1… (как в машинном
        переводе) — их не «улучшит» даже маленькая модель, — а после
        перевода возвращаются на место.
        """
        from dataclasses import replace
        from . import markup

        masked, originals, sign = markup.mask(entry.source)
        probe = replace(entry, source=masked, neighbors=[])
        user, _ = build_user_message([probe], glossary, self.game_title)
        system = system_prompt(self.source_lang) + (
            f"\n\nIMPORTANT: tokens like {sign}0, {sign}1 are placeholders for markup. "
            "Keep every one of them exactly once, where it belongs in the sentence.")
        try:
            parsed = parse_reply(self.client.chat(system, user, max_tokens=self._max_tokens([entry])))
        except (_BadReply, ValueError, TranslatorError):
            return None
        text = parsed.get("1")
        if not text:
            return None
        restored, ok = markup.unmask(text, originals, sign, masked_source=masked)
        return restored if ok else None

    def shorten(self, text: str, limit: int, source: str) -> Optional[str]:
        try:
            reply = self.client.chat("You are an editor of Russian game localization.",
                                     shorten_prompt(limit, source, text, self.source_lang),
                                     want_json=False, max_tokens=200 if self.client.local else None)
        except (TranslatorError, _BadReply):
            return None
        return reply.strip().strip('"«»').strip() or None
