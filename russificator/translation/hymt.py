"""Машинный перевод нейросетью-переводчиком Hy-MT2 от Tencent (лицензия Apache 2.0).

Hy-MT2 — не чат-модель, а модель только для перевода: 33 языка, в том числе японский, китайский и
корейский (OPUS-MT понимает только английский). Версия на 1,8 млрд параметров весит 1,1 ГБ и работает
даже без видеокарты: на старом Xeon E5-2660 — 1,2–1,5 с на строку, на RX 560 — 0,6 с (замер 2026-11-09).
Движок — тот же llama.cpp, что у нейросети на ПК; сервер ведёт четыре строки одновременно.

Пачку строк в JSON, как Gemma, модель не держит (возвращает часть строк в другом виде) — строки
переводятся по одной, её родными подсказками (карточка модели на Hugging Face). Поверх модели:
  * подписи интерфейса («Continue», «Options») — из встроенного словаря: без контекста модель пишет
    «Продолжайте», «Варианты»;
  * разметка и коды движков прячутся маркерами @0, @1… и возвращаются на место; если модель маркер
    потеряла — строка переводится ещё раз с разметкой как есть и просьбой её сохранить;
  * термины игры — подсказкой «X translates to Y» (так модель обучена принимать словарь);
  * КАПС переводится обычным регистром и возвращается в КАПС, названия площадок («Discord») не переводятся;
  * зациклившийся или пустой ответ — повтор с низкой температурой, потом строка остаётся сервису перевода
    (он попробует ещё раз и отдаст запасному переводчику).
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
import time
from typing import Dict, List, Optional, Tuple

from .. import net
from ..core.universal import Entry
from . import edges, lang, local_llm, markup, runs
from .base import StatusFn, Translator, TranslatorError, _noop
from .glossary import ui_phrase
from .markup import join_soft_wraps, rewrap

log = logging.getLogger("russificator.hymt")

PRESET = local_llm.ModelPreset(
    "hymt2-1.8b", "Hy-MT2 1.8B", "tencent/Hy-MT2-1.8B-GGUF", "Hy-MT2-1.8B-Q4_K_M.gguf", 1.13, 3, 2,
    "Нейросеть-переводчик Tencent: 33 языка, около секунды на строку даже без видеокарты.",
    1133080448, "dc5f44fcf1fa496ee7ad725982c0c8c553a4de00259b53af84c4b89fb0c06699",
    mirror_repo="Tencent-Hunyuan/Hy-MT2-1.8B-GGUF")

#: одновременных строк на сервере (замер: 4 слота — в 1,3–1,5 раза быстрее одного и на ЦП, и на видеокарте)
SLOTS = 4
#: рекомендованные Tencent параметры для 1.8B и 7B
SAMPLING = {"temperature": 0.7, "top_p": 0.6, "top_k": 20, "repeat_penalty": 1.05}

_TASK = ("Translate the following text into Russian. Note that you should only output the translated result "
         "without any additional explanation:\n\n")
_TASK_TERMS = ("Translate the following text into Russian. Note that you must ONLY output the translated result "
               "without any additional explanation:\n\n")
#: пересказ подсказки в ответе вместо (или вместе с) переводом. Родная подсказка Tencent для текста со
#: служебными знаками («…retain the exact same number of delimiters…») так и выходила: «Необходимо сохранить
#: точное количество разделителей…» перед переводом (4 строки из 93) — поэтому её нет совсем
_ECHO_RE = re.compile(r"разделител|без дополнительн\w* объяснен|only output the translat|translate the following",
                      re.I)
_PREFIX_RE = re.compile(r"^\s*(?:перевод|translation|russian|русский)\s*[:：]\s*", re.I)


def installed() -> bool:
    return local_llm.model_installed(PRESET)


def model_path():
    return local_llm.model_path(PRESET)


_STYLE = re.compile(r"\{(cps|size|font|color|alpha|b|i|u|s)(?:=[^{}\r\n]+)?\}")
_JAPANESE = re.compile(r"[ぁ-ゖァ-ヺー一-鿿々]{2,24}")


def _unframe(text: str) -> Tuple[str, str, str]:
    """Keep style runs spanning the whole line out of the model prompt."""
    left, right = 0, len(text)
    for _ in range(8):
        tag = _STYLE.match(text, left)
        if not tag:
            break
        closing = "{/" + tag[1] + "}"
        if not text.endswith(closing, 0, right):
            break
        end = right - len(closing)
        if end <= tag.end() or closing in text[tag.end():end]:
            break  # Empty or multiple separately formatted runs.
        left, right = tag.end(), end
    return text[:left], text[left:right], text[right:]


def _has_style(text: str) -> bool:
    return "{" in text and any(_unframe(line.strip())[0] for line in text.split("\n"))


def _prepare_text(text: str):
    squeezed, lengths = runs.squeeze(text)
    joined, layout = join_soft_wraps(squeezed)
    return joined, layout, lengths, ui_phrase(joined)


def _line_input(line: str, language: str) -> Tuple[str, str, str, Optional[str]]:
    """Return the visible model input or the ready-made answer for a local line."""
    from .machine import _strip
    lead, core, trail = _strip(line)
    opening, body, closing = _unframe(core)
    if opening:
        before, core, after = _strip(body)
        lead, trail = lead + opening + before, after + closing + trail
    if not core or not lang.translatable(core, language):
        return lead, core, trail, core
    return lead, core, trail, ui_phrase(core)


class HyMTTranslator(Translator):
    title = "Машинный перевод: Hy-MT2"
    context_aware = False
    max_batch_items = 6
    max_batch_chars = 1600

    def __init__(self, use_gpu: bool = True, threads: int = 0):
        self.cache_id = "mt:hy-mt2-1.8b-q4km"
        self.parallel = SLOTS
        self.use_gpu = use_gpu
        self.threads = threads
        self.server: Optional[local_llm.LlamaServer] = None
        self._url = ""
        self._lock = threading.Lock()

    def memory_ns(self, source: str) -> str:
        ns = super().memory_ns(source)
        return ns + ":style" if _has_style(source) else ns

    def rules_version(self) -> int:
        return 1  # Outer presentation tags no longer appear as marker tokens.

    def redo(self, source: str, translation: str, old_version: int) -> bool:
        return old_version < 1 and _has_style(source)

    def japanese_name(self, term: str) -> Optional[str]:
        """Probe a recurrent name in isolation. Ignore uncertain output."""
        if not _JAPANESE.fullmatch(term):
            return None
        prompt = "Передай русскими буквами японское имя. В ответе только имя.\n\n" + term
        out, why = self._ask(prompt, 64, 0.1)
        name = out.strip()
        if why != "length" and re.fullmatch(r"[А-ЯЁ][а-яё]{1,18}(?:[ -][А-ЯЁ][а-яё]{1,18}){0,2}", name):
            return name
        return None

    def term_context(self, source: str, glossary: Dict[str, str]) -> str:
        """Only the relevant glossary entries affect this model's response."""
        if not glossary:
            return ""
        key = source.strip()
        if glossary.get(key):
            context = {key: glossary[key]}
        else:
            joined, _, _, ready = _prepare_text(source)
            if ready is not None:
                return ""
            # The model has a separate glossary budget for each actual prompt.
            # Keep insertion order: reference order is part of the prompt too.
            prompts = []
            for line in joined.split("\n"):
                _, core, _, ready = _line_input(line, self.source_lang)
                prompts.append(_terms_in(core, glossary) if ready is None else {})
            if not any(prompts):
                return ""
            context = prompts[0] if len(prompts) == 1 else prompts
        data = json.dumps(context, ensure_ascii=False).encode("utf-8")
        return hashlib.sha256(data).hexdigest()

    def supports(self, lang_code: str) -> bool:
        return True

    # ---------- подготовка ----------

    def prepare(self, status: StatusFn = _noop, cancel: Optional[threading.Event] = None) -> None:
        with self._lock:
            exe = local_llm.install_runtime(status, cancel)
            model = local_llm.install_model(PRESET, status, cancel)
            if self.server is None or self.server.proc is None:
                self.server = local_llm.start_server(
                    exe, model, self.use_gpu, self.threads, status, cancel, parallel=SLOTS, ctx=2048 * SLOTS,
                    what="Переводчик Hy-MT2", instead="переводчик OPUS-MT или облачную нейросеть")
            self._url = self.server.base_url + "/chat/completions"
        status("Проверка переводчика…", None)
        probe = self._ask(_TASK + "Press any key to continue.", 64)[0]
        if not re.search("[А-Яа-яЁё]", probe):
            raise TranslatorError(f"Переводчик Hy-MT2 отвечает некорректно: «{probe[:80]}»")
        status("Переводчик Hy-MT2 готов", 1.0)

    def close(self) -> None:
        if self.server is not None:
            self.server.stop()
            self.server = None

    # ---------- запрос ----------

    def _ask(self, prompt: str, max_tokens: int, temperature: Optional[float] = None) -> Tuple[str, str]:
        """(ответ модели, причина конца). Сервер упал — фатальная ошибка: строки дальше переводить нечем."""
        if not self._url:
            self.prepare()
        payload = {"messages": [{"role": "user", "content": prompt}], "max_tokens": max_tokens, **SAMPLING}
        if temperature is not None:
            payload["temperature"] = temperature
        for attempt in range(3):
            try:
                data = net.post_json(self._url, payload, timeout=600)
            except net.NetError as exc:
                proc = self.server.proc if self.server is not None else None
                if proc is None or proc.poll() is not None:
                    raise TranslatorError("Переводчик Hy-MT2 перестал работать (процесс движка завершился). "
                                          f"Журнал: {self.server.log_path if self.server else ''}") from None
                if attempt == 2:
                    raise TranslatorError(f"Переводчик Hy-MT2 не отвечает: {exc}", fatal=False) from None
                time.sleep(1.0 + attempt)
                continue
            try:
                choice = data["choices"][0]
                text = (choice.get("message") or {}).get("content") or ""
            except (KeyError, IndexError, TypeError, AttributeError):
                text, choice = "", {}
            return str(text).strip(), str(choice.get("finish_reason") or "")
        return "", ""

    def _translate_one(self, text: str, terms: Dict[str, str]) -> Optional[str]:
        """Одна строка (без переносов) → перевод или None (пусто, зациклилась, объясняет вместо перевода)."""
        if terms:
            ref = "".join(f"{k} translates to {v}\n" for k, v in terms.items())
            prompt = "Reference the following translations:\n" + ref + "\n" + _TASK_TERMS + text
        else:
            prompt = _TASK + text
        limit = min(2048, int(len(text) * 2.5) + 48)
        for temperature in (None, 0.2):
            out, why = self._ask(prompt, limit, temperature)
            out = _clean(text, out)
            mixed = edges.new_mixed_script(text, out)
            if out and why != "length" and not _looped(text, out) and not _echo(text, out) and not mixed:
                return out
            # At low temperature the same instruction often repeats a corrupt
            # transliteration. Vary the language of the one existing retry;
            # keep named terms and protected tokens and validate it as usual.
            if mixed and temperature is None:
                language = {"ja": "японского", "zh": "китайского", "ko": "корейского"}.get(self.source_lang)
                if language:
                    context = "".join(f"{k} → {v}\n" for k, v in terms.items())
                    prompt = context + f"Переведите с {language} на русский. Только перевод.\n\n" + text
            log.info("Hy-MT2: плохой ответ (%s) на «%s»: «%s»", why or "пусто", text[:60], out[:80])
        return None

    # ---------- перевод ----------

    def translate(self, entries: List[Entry], glossary: Dict[str, str]) -> Dict[str, str]:
        out: Dict[str, str] = {}
        for e in entries:
            forced = glossary.get(e.source.strip())
            if forced:
                out[e.id] = forced
                continue
            tr = self.translate_text(e.source, glossary)
            if tr:
                out[e.id] = tr
        return out

    def translate_texts(self, texts: List[str]) -> List[str]:
        """Для живого перевода и тестов: строки без словаря игры (непереведённая — как была)."""
        return [self.translate_text(t, {}) or t for t in texts]

    def translate_text(self, text: str, glossary: Dict[str, str]) -> Optional[str]:
        joined, layout, lengths, ready = _prepare_text(text)
        if ready is not None:
            result: Optional[str] = ready
        else:
            lines = []
            for line in joined.split("\n"):
                done = self._line(line, glossary)
                if done is None:
                    return None
                lines.append(done)
            result = "\n".join(lines)
        if layout:
            result = rewrap(result, layout)
        return runs.expand(result, lengths)

    def _line(self, line: str, glossary: Dict[str, str]) -> Optional[str]:
        from .machine import _BRAND_RE, _decap, _is_caps, _leftover, _mask_brands, _no_additions, _spaced
        lead, core, trail, ready = _line_input(line, self.source_lang)
        if ready is not None:
            return lead + ready + trail
        masked, originals, sign = markup.mask(core, "@#&*$")
        if _BRAND_RE.search(masked):
            masked = _mask_brands(masked, originals, sign)
        caps = _is_caps(markup.plain_text(core))
        # маркер, приклеенный к слову («@0Attack@1»), модель считает кодом и слово не переводит: ей он даётся
        # через пробел, а после перевода приклеивается обратно (unmask по masked_source)
        src = _spaced(masked, sign) if originals else masked
        src = _sentence_case(src) if caps else src
        terms = _terms_in(core, glossary)
        tr = self._translate_one(src, terms)
        if tr is None:
            return None
        # Заглавный Регистр и КАПС внутри фразы модель принимает за названия и оставляет английскими
        # («with <color>RED SHADOW</color>»): та же строка обычным регистром — берётся вариант, где английского
        # меньше (как у OPUS-MT)
        if _leftover(src, tr) and _decap(src) != src:
            alt = self._translate_one(_decap(src), terms)
            if alt is not None and _leftover(src, alt) < _leftover(src, tr):
                tr = alt[:1].upper() + alt[1:] if src[:1].isupper() else alt
        tr = _no_additions(src, tr)
        if caps:
            tr = tr.upper()                     # маркеры @N от этого не меняются
        restored, ok = markup.unmask(tr, originals, sign, masked_source=masked)
        if not ok:
            # модель потеряла маркер: та же строка с разметкой как есть — разметку она обычно сохраняет
            raw = self._translate_one(core, terms)
            if raw is None or not markup.same_markup(core, raw):
                log.info("Hy-MT2: разметка потеряна в «%s»", core[:60])
                return None
            restored = raw.upper() if caps else raw
        return lead + restored + trail


def _sentence_case(text: str) -> str:
    """КАПС → обычный регистр (первая буква заглавная): капсом модель пишет транслит или оставляет английский."""
    low = text.lower()
    return low[:1].upper() + low[1:]


def _terms_in(text: str, glossary: Dict[str, str], limit: int = 12) -> Dict[str, str]:
    """Термины словаря игры, которые есть в строке (целым словом, без учёта регистра)."""
    if not glossary:
        return {}
    low = markup.plain_text(text).lower()
    found: Dict[str, str] = {}
    for src, dst in glossary.items():
        s = (src or "").strip()
        if not s or not dst or len(s) < 2 or s.lower() not in low:
            continue
        # Japanese particles attach directly to the term. A Latin
        # identifier or a longer uninterrupted katakana word must not match.
        word = re.escape(s.lower())
        boundary = r"(?<!\w)" + word + r"(?!\w)"
        if _JAPANESE.fullmatch(s):
            boundary = r"(?:(?<!\w)|(?<=[のはがもをとにへで]))" + word + r"(?:(?!\w)|(?=[のはがもをとにへで]))"
            # A subject can follow an attributive verb with no intervening
            # particle. Require a script change and a trailing subject marker.
            if re.match(r"[ァ-ヺ一-鿿]", s):
                boundary += r"|(?<=[たる])" + word + r"(?=[はがも])"
        if re.search(boundary, low):
            found[s] = dst
            if len(found) >= limit:
                break
    return found


def _clean(source: str, out: str) -> str:
    """Ответ модели → перевод: без приписки «Перевод:», без кавычек, которых нет в оригинале, в одну
    строку, если оригинал в одну строку."""
    out = _PREFIX_RE.sub("", out or "").strip()
    if "\n" not in source and "\n" in out:
        out = " ".join(p.strip() for p in out.splitlines() if p.strip())
    for a, b in (("«", "»"), ('"', '"'), ("“", "”")):
        if out.startswith(a) and out.endswith(b) and len(out) > 2 and not source.strip().startswith(("\"", "“", "«")):
            out = out[1:-1].strip()
    return out


def _echo(source: str, out: str) -> bool:
    """В ответе — пересказ подсказки, а не только перевод."""
    return bool(_ECHO_RE.search(out)) and not _ECHO_RE.search(source)


def _looped(source: str, out: str) -> bool:
    """Зациклившийся ответ: намного длиннее оригинала или одно и то же слово подряд много раз."""
    if len(out) > max(40, lang.display_width(source) * 4):
        return True
    return bool(re.search(r"(\b\w{2,}\b)(?:[\s,.!?…-]+\1\b){5,}", out, re.I))
