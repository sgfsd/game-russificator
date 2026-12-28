"""Окно программы: нативное окно (pywebview/WebView2) с интерфейсом на HTML/CSS.

Python-часть — объект :class:`Api`, методы которого вызываются из
JavaScript (``window.pywebview.api.<метод>``). Долгие операции (загрузка
моделей, русификация) идут в фоновых потоках, а прогресс уходит в окно
событиями ``window.onBackendEvent({...})``.
"""

from __future__ import annotations

import json
import logging
import os
import queue
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path
from typing import Any, Dict, List, Optional

import russificator
from .. import branding, paths, settings
from ..translation import AUTHOR_CONTACT, AUTHOR_TELEGRAM

log = logging.getLogger("russificator.ui")

WEB = Path(__file__).resolve().parent / "web"


def _games_safe_mode(game: Path) -> bool:
    from .games import safe_mode
    return safe_mode(game)


def _open_path(path: Path) -> None:
    if sys.platform == "win32":
        os.startfile(str(path))  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
    else:
        _xdg_open(str(path))


def _xdg_open(target: str) -> bool:
    """Linux: открыть файл, папку или ссылку (в том числе steam://) программой системы."""
    try:
        subprocess.Popen(["xdg-open", target], env=paths.system_env(), stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
        return True
    except OSError:
        return False


def _open_url(url: str) -> None:
    if sys.platform.startswith("linux") and _xdg_open(url):
        return
    webbrowser.open(url)


#: Linux и Steam Deck: игра для Windows работает через Proton — запускает её Steam (или Heroic), не программа
LINUX_EXE = ("Это игра для Windows — в Linux и на Steam Deck её запускает Steam (или Heroic) через Proton. "
             "Запустите её там как обычно.")


def _translator_title(translator_id: str) -> str:
    """«LocalTranslator:llm:gemma4-e2b» → «нейросеть на ПК (gemma4-e2b)» — для вопроса о прогрессе."""
    kind, _, cache = translator_id.partition(":")
    name = cache.split(":", 1)[-1] if ":" in cache else cache
    if kind == "MachineTranslator":
        if cache.startswith("mt:opus-"):
            return "машинный перевод OPUS-MT"
        if cache.startswith("mt:argos-en-ru-"):
            version = cache[len("mt:argos-en-ru-"):]
            return "машинный перевод Argos" + (" " + version if version != "unknown" else "")
        return "машинный перевод (модель не записана)"
    if kind == "HyMTTranslator":
        return "машинный перевод Hy-MT2"
    if kind == "LocalTranslator":
        return f"нейросеть на ПК ({name})"
    if kind == "CloudTranslator":
        return f"облачная нейросеть ({name})"
    return name or translator_id


def _count(value) -> int:
    """Неотрицательное целое из чужих данных (package.json архива) или 0."""
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


def _dir_size(p: Path) -> int:
    if p.is_file():
        return p.stat().st_size
    if not p.is_dir():
        return 0
    return sum(f.stat().st_size for f in p.rglob("*") if f.is_file())


class Api:
    """Методы, доступные интерфейсу. Всё, что возвращается, — JSON-совместимое."""

    def __init__(self) -> None:
        self._window = None
        from .. import migrate
        self._migrated = migrate.run()             # новая версия в новой папке — данные прошлой (issue #8)
        self._cfg = settings.load()
        settings.apply_data_dir(self._cfg)
        self._session_keys: Dict[str, str] = {}   # ключи, которые не просили запоминать
        self._task_lock = threading.Lock()
        self._task: Optional[threading.Thread] = None
        self._cancel = threading.Event()
        self._closing = threading.Event()          # окно закрывается: в него больше ничего не пишем
        self._events: "queue.Queue[Optional[Dict[str, Any]]]" = queue.Queue()
        self._stopper: Optional[threading.Thread] = None
        self._last_progress = 0.0
        self._live = None                         # LiveServer живого перевода
        self._live_cancel = threading.Event()
        self._detected: Dict[str, Any] = {}       # что определил detect() — для отчёта об ошибке
        from .games import Library
        self._library = Library(self._emit)

    # ---------- связь с окном ----------

    def _bind(self, window) -> None:
        self._window = window
        threading.Thread(target=self._pump_events, name="ui-events", daemon=True).start()

    def _emit(self, event: Dict[str, Any]) -> None:
        """Отправить событие в окно, не дожидаясь его. ``evaluate_js`` ждёт ответа от потока окна, и
        тот, кто вызвал его из потока окна (обработчик закрытия) или пока окно закрывается, ждёт
        вечно — программа «не отвечает». Поэтому в окно пишет только отдельный поток, по очереди."""
        if self._window is None or self._closing.is_set():
            return
        if event.get("type") in ("progress", "status", "download") and not event.get("final"):
            now = time.monotonic()
            if now - self._last_progress < 0.1:
                return
            self._last_progress = now
        self._events.put(event)

    def _pump_events(self) -> None:
        while True:
            batch = [self._events.get()]
            while True:                            # накопившееся — одним вызовом
                try:
                    batch.append(self._events.get_nowait())
                except queue.Empty:
                    break
            if None in batch or self._closing.is_set():
                return
            script = ";".join(f"window.onBackendEvent({json.dumps(e, ensure_ascii=False)})" for e in batch)
            try:
                self._window.evaluate_js(script)
            except Exception:  # noqa: BLE001
                log.debug("окно не приняло событие", exc_info=True)

    def begin_shutdown(self) -> None:
        """Окно закрывается (вызывается в потоке окна): только подаём сигналы и сразу возвращаемся —
        ничего не ждём и в окно не пишем."""
        self._closing.set()
        self._events.put(None)
        self.cancel_task()
        self._stopper = threading.Thread(target=self.stop_live, name="ui-shutdown", daemon=True)
        self._stopper.start()

    def finish_shutdown(self, timeout: float = 30.0) -> None:
        """Окно уже закрыто: даём текущей операции остановиться по отмене — запись файлов игры не
        обрывается на полуслове. Дольше ``timeout`` не ждём."""
        deadline = time.monotonic() + timeout
        for t in (self._task, self._stopper):
            if t is not None and t.is_alive():
                t.join(max(0.0, deadline - time.monotonic()))

    def _run_task(self, name: str, fn) -> Dict[str, Any]:
        with self._task_lock:
            if self._task is not None and self._task.is_alive():
                return {"ok": False, "error": "Дождитесь окончания текущей операции."}
            self._cancel = threading.Event()

            def wrapper():
                try:
                    fn()
                except Exception as exc:  # noqa: BLE001
                    log.exception("Задача %s упала", name)
                    self._emit({"type": "task_error", "task": name, "message": str(exc), "final": True})

            self._task = threading.Thread(target=wrapper, name=name, daemon=True)
            self._task.start()
        return {"ok": True}

    # ---------- состояние ----------

    def init(self) -> Dict[str, Any]:
        from ..translation import local_llm, machine
        from ..translation.cloud import PROVIDERS
        cfg = dict(self._cfg)
        keys = cfg.pop("cloud_keys", {}) or {}
        return {
            "version": russificator.__version__,
            "settings": cfg,
            "saved_keys": {p: bool(v) for p, v in keys.items()},
            "providers": [{
                "id": p.id, "title": p.title, "base_url": p.base_url, "model": p.default_model,
                "key_url": p.key_url, "note": p.note, "needs_key": p.needs_key, "key_label": p.key_label,
            } for p in PROVIDERS.values()],
            "presets": self._presets(),
            "machine": self._machine_info(),
            "ram_gb": round(local_llm.total_ram_gb(), 1),
            "runtime_installed": local_llm.server_exe() is not None,
            "author": {"telegram": AUTHOR_TELEGRAM, "url": AUTHOR_CONTACT},
            "issues_url": f"{branding.GITHUB_URL}/issues",
            "data_dir": str(paths.app_home()),
            "migrated": self._migrated or "",
            "platform": sys.platform, "steamdeck": paths.is_steam_deck(),
            "frozen": paths.is_frozen(), "in_steam": self._in_steam(),
        }

    @staticmethod
    def _in_steam() -> bool:
        if sys.platform == "win32":
            return False
        from .. import steamdeck
        return steamdeck.launched_by_steam()

    def _machine_info(self) -> Dict[str, Any]:
        """Машинный перевод: какой переводчик работает и что из двух скачано."""
        from .. import net
        from ..translation import hymt, local_llm, machine, machine_engine
        p = hymt.PRESET
        return {"installed": machine.is_installed(), "size_mb": machine.installed_size_mb(),
                "download_mb": machine.APPROX_SIZE_MB, "engine": machine_engine(self._cfg),
                "choice": self._cfg.get("machine_model") or "",
                "hymt": {"id": p.id, "title": p.title, "size_gb": p.size_gb, "installed": hymt.installed(),
                         "partial": 0 if hymt.installed() else net.partial_bytes(local_llm.model_path(p)),
                         "runtime": local_llm.server_exe() is not None}}

    def machine_info(self) -> Dict[str, Any]:
        return self._machine_info()

    def _presets(self) -> List[Dict[str, Any]]:
        from .. import net
        from ..translation import local_llm
        return [{
            "id": p.id, "title": p.title, "description": p.description, "size_gb": p.size_gb,
            "min_ram_gb": p.min_ram_gb, "good_vram_gb": p.good_vram_gb,
            "installed": local_llm.model_installed(p),
            "partial": 0 if local_llm.model_installed(p) else net.partial_bytes(local_llm.model_path(p)),
        } for p in local_llm.PRESETS]

    def hardware(self) -> Dict[str, Any]:
        """Железо и рекомендация модели (видеокарты видны после установки llama.cpp)."""
        from ..translation import local_llm
        gpus = local_llm.gpu_devices()
        vram = max((g["vram_gb"] for g in gpus), default=None)
        return {"ram_gb": round(local_llm.total_ram_gb(), 1), "gpus": gpus,
                "gpu_known": local_llm.server_exe() is not None, "gpu_error": local_llm.gpu_probe_error(),
                "recommended": local_llm.recommend_preset(vram_gb=vram if vram is not None else 0)}

    def gpu_help(self) -> Dict[str, Any]:
        """Для окна советов «нейросеть не запускается / видеокарта не видна»: что видит нейросеть, где её
        движок (его указывают в настройках графики Windows) и журнал запуска."""
        from ..translation import local_llm
        exe = local_llm.server_exe()
        log_file = paths.logs_dir() / "llama-server.log"
        gpus = local_llm.gpu_devices() if exe is not None else []
        return {"platform": sys.platform, "steamdeck": paths.is_steam_deck(),
                "exe": str(exe) if exe else "", "log": str(log_file) if log_file.is_file() else "",
                "gpus": gpus, "gpu_error": local_llm.gpu_probe_error(), "start_mode": local_llm.start_mode(),
                "use_gpu": bool(self._cfg.get("local_gpu", True))}

    def add_to_steam(self) -> Dict[str, Any]:
        """Steam Deck и Linux: программа в библиотеке Steam (для игрового режима). Steam закрывается на
        несколько секунд — иначе он перезапишет список при выходе."""
        from .. import steamdeck
        return dict(steamdeck.add_with_restart())

    def open_system(self, what: str) -> Dict[str, Any]:
        """Системные настройки для советов: «graphics» — настройки графики Windows (какой видеокарте
        отдавать программу), «devices» — Диспетчер устройств."""
        if sys.platform != "win32":
            return {"ok": False, "error": "Есть только в Windows."}
        try:
            if what == "graphics":
                os.startfile("ms-settings:display-advancedgraphics")  # type: ignore[attr-defined]
            elif what == "devices":
                subprocess.Popen(["mmc.exe", "devmgmt.msc"], creationflags=0x08000000)
            else:
                return {"ok": False, "error": f"неизвестно: {what}"}
        except OSError as exc:
            return {"ok": False, "error": str(exc)}
        return {"ok": True}

    def bug_report(self) -> Dict[str, Any]:
        """Отчёт об ошибке для issue на GitHub (markdown): версия, система, железо, способ перевода,
        игра и движок, хвост журнала. Ключи API и домашняя папка из текста вычищены."""
        from .. import report
        from ..translation import local_llm, machine
        from ..translation.cloud import PROVIDERS
        cfg = self._cfg
        hw = self.hardware()
        gpus = [f"{g['name']} ({g['vram_gb']:.0f} ГБ)" for g in hw["gpus"]] or report.gpu_names()
        mode = cfg.get("mode", "machine")
        if mode == "local":
            custom = cfg.get("local_custom_model") or ""
            preset = local_llm.PRESET_BY_ID.get(cfg.get("local_model") or "") \
                or local_llm.PRESET_BY_ID[hw["recommended"]]
            model = f"свой файл {Path(custom).name}" if custom else preset.title
            how = "локальная нейросеть (llama.cpp)"
            ready = "да" if custom or local_llm.model_installed(preset) else "нет"
            ready += "" if hw["gpu_known"] else ", llama.cpp не установлен"
        elif mode == "cloud":
            prov = PROVIDERS.get(cfg.get("cloud_provider") or "")
            model = cfg.get("cloud_model") or (prov.default_model if prov else "")
            how = f"нейросеть по API — {prov.title if prov else cfg.get('cloud_provider')}"
            if cfg.get("cloud_provider") == "custom" or not prov:
                how += " (свой адрес)"
            ready = "да" if self._key(cfg.get("cloud_provider") or "") or (prov and not prov.needs_key) else "нет ключа"
        else:
            from ..translation import HYMT, hymt, machine_engine
            how = "машинный переводчик"
            if machine_engine(cfg) == HYMT:
                model = "Hy-MT2 1.8B (llama.cpp)"
                ready = "да" if hymt.installed() else "нет"
                ready += "" if hw["gpu_known"] else ", llama.cpp не установлен"
            else:
                model = "OPUS-MT en→ru" if machine.big_installed() else "Argos en→ru"
                ready = "да" if machine.is_installed() else "нет"
        live = self._live_call("/status", timeout=0.3)
        facts: Dict[str, Any] = {
            "system": {
                "Версия программы": f"{russificator.__version__} ({report.program_build()})",
                "Windows": report.windows_name(),
                "ОЗУ": f"{hw['ram_gb']:g} ГБ",
                "Видеокарта": ", ".join(gpus) or "не определена",
            },
            "translation": {
                "Способ": how,
                "Модель": model,
                "Модель установлена": ready,
                "Видеокарта для нейросети": ("да" if cfg.get("local_gpu", True) else "нет") if mode == "local" else "",
                "Живой перевод поверх экрана": f"включён, способ {cfg.get('live_mode', 'auto')}"
                if live else "выключен",
            },
            "game": {},
        }
        game = cfg.get("game_dir") or ""
        if game:
            det = self._detected if self._detected.get("path") == game else {}
            engine = det.get("engine") or ""
            if not engine and Path(game).is_dir():
                from ..library import quick_engine
                engine = {"unity": "Unity", "renpy": "Ren'Py", "rpgmaker": "RPG Maker"}.get(
                    quick_engine(Path(game)), "")
            facts["game"] = {
                "Название": Path(game).name,
                "Папка": game,
                "Движок": engine or "не определён",
                "Как определён": det.get("details") or "",
                "Русифицирована": self._russified(game),
            }
        secrets = [self._key(p) for p in set(self._session_keys) | set(cfg.get("cloud_keys") or {})]
        logs = paths.logs_dir()
        text = report.build(facts, logs / "russificator.log", logs / "russificator.prev.log", secrets)
        return {"ok": True, "text": text}

    @staticmethod
    def _russified(game: str) -> str:
        from ..core.backup import GameBackup
        try:
            b = GameBackup(Path(game))
            return ("да" if b.check()[0] else "да, но файлы игры менялись после русификации") if b.exists else "нет"
        except Exception:  # noqa: BLE001
            return ""

    def save_settings(self, partial: Dict[str, Any]) -> Dict[str, Any]:
        partial = {k: v for k, v in (partial or {}).items() if k in settings.DEFAULTS and k != "cloud_keys"}
        data_dir_changed = "data_dir" in partial and partial["data_dir"] != self._cfg.get("data_dir")
        self._cfg.update(partial)
        settings.save(self._cfg)
        if data_dir_changed:
            settings.apply_data_dir(self._cfg)
        return {"ok": True, "data_dir": str(paths.app_home())}

    # ---------- ключи API ----------

    def set_api_key(self, provider: str, key: str, remember: bool) -> Dict[str, Any]:
        key = (key or "").strip()
        keys = dict(self._cfg.get("cloud_keys") or {})
        if remember and key:
            keys[provider] = settings.protect(key)
            self._session_keys.pop(provider, None)
        else:
            keys.pop(provider, None)
            if key:
                self._session_keys[provider] = key
            else:
                self._session_keys.pop(provider, None)
        self._cfg["cloud_keys"] = keys
        settings.save(self._cfg)
        return {"ok": True, "saved": bool(remember and key)}

    def _key(self, provider: str, explicit: str = "") -> str:
        if explicit and explicit.strip():
            return explicit.strip()
        if provider in self._session_keys:
            return self._session_keys[provider]
        return settings.unprotect((self._cfg.get("cloud_keys") or {}).get(provider, ""))

    def list_models(self, provider: str, base_url: str = "", key: str = "") -> Dict[str, Any]:
        from ..translation.cloud import list_models
        try:
            return {"ok": True, "models": list_models(provider, self._key(provider, key), base_url)}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": str(exc)}

    def test_cloud(self, provider: str, base_url: str, model: str, key: str = "") -> Dict[str, Any]:
        from ..translation.cloud import CloudTranslator
        from ..core.universal import Entry
        try:
            tr = CloudTranslator(provider, self._key(provider, key), base_url=base_url, model=model)
            out = tr.translate([Entry(id="t", source="Welcome back, traveler! Your journey continues.")], {})
            text = out.get("t")
            if not text:
                return {"ok": False, "error": "Модель ответила, но без перевода — попробуйте другую модель."}
            return {"ok": True, "sample": text}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": str(exc)}

    # ---------- диалоги ----------

    def pick_folder(self) -> Optional[str]:
        import webview
        res = self._window.create_file_dialog(webview.FileDialog.FOLDER)
        return res[0] if res else None

    def pick_file(self, kind: str) -> Optional[str]:
        import webview
        types = {"font": ("Шрифты (*.ttf;*.otf)",), "gguf": ("Модели GGUF (*.gguf)",)}.get(kind, ("Все файлы (*.*)",))
        res = self._window.create_file_dialog(webview.FileDialog.OPEN, file_types=types)
        return res[0] if res else None

    def open_url(self, url: str) -> None:
        _open_url(url)

    def open_folder(self, path: str) -> None:
        p = Path(path)
        if p.exists():
            _open_path(p)

    def open_data_folder(self) -> None:
        _open_path(paths.app_home())

    # ---------- игра ----------

    def detect(self, path: str) -> Dict[str, Any]:
        from ..core.backup import GameBackup
        from ..core.pipeline import project_dir
        from ..core.universal import TranslationProject
        from ..core.plugin_api import EngineNotDetectedError
        from ..library import find_root
        p = Path(path or "")
        if not p.is_dir():
            return {"ok": False, "error": "Папка не найдена."}
        moved = ""
        root = find_root(p)
        if root is not None and root in p.parents:  # выбрали папку внутри игры (www, Game_Data…) — берём корень
            moved, p = str(p), root
        try:
            plugin, det = russificator.detect_engine(p)
        except EngineNotDetectedError:
            root = find_root(p)                 # выбрали папку над игрой (с одной игрой внутри)
            if root is None or root == p:
                return {"ok": False, "error": "В этой папке не найдена игра на Unity, Ren'Py или RPG Maker. "
                                              "Выберите корень игры — папку, где лежит её .exe. Для других "
                                              "движков есть «Живой перевод»."}
            try:
                plugin, det = russificator.detect_engine(root)
            except Exception as exc:  # noqa: BLE001
                return {"ok": False, "error": str(exc)}
            moved, p = moved or str(p), root
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": str(exc)}
        progress = None
        try:
            proj = TranslationProject.load(project_dir(p))
            st = proj.stats()
            progress = {"total": st["total"], "done": st["translated"] + st["approved"]}
        except Exception:  # noqa: BLE001
            pass
        self._cfg["game_dir"] = str(p)
        settings.save(self._cfg)
        self._detected = {"path": str(p), "engine": det.engine_name or plugin.title, "details": det.details}
        from ..core.package import can_export
        exportable, why = can_export(p)
        backup = GameBackup(p)
        intact = (backup.check()[0] and not backup.pending) if backup.exists else True
        return {"ok": True, "path": str(p), "moved_from": moved,
                "engine": det.engine_name or plugin.title, "confidence": det.confidence,
                "details": det.details, "notes": det.notes, "name": p.name,
                "russified": backup.exists, "intact": intact, "progress": progress,
                "interrupted": backup.exists and backup.pending,
                "engine_id": plugin.engine_id, "live": bool(plugin.supports_live),
                "can_export": exportable, "export_reason": why,
                "from_package": bool((backup.info or {}).get("package")),
                "safe_mode": _games_safe_mode(p), "safe_supported": bool(plugin.supports_safe_mode)}

    def safe_mode_set(self, path: str, on: bool) -> Dict[str, Any]:
        """«Безопасный режим» игры: перевод — на экране (словарь), а строки, по которым игра что-то ищет
        (ключи, имена объектов, условия событий), в данных остаются английскими. Запоминается для игры и
        действует со следующей русификации (готовые строки берутся из памяти)."""
        from ..core.pipeline import project_dir, remember_safe_mode
        p = Path(path)
        try:
            plugin, _ = russificator.detect_engine(p)
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": str(exc)}
        if on and not plugin.supports_safe_mode:
            return {"ok": False, "error": "У этого движка нет безопасного режима: перевод и так ставится словарём "
                                          "на экране, данные игры не меняются."}
        remember_safe_mode(project_dir(p), bool(on))
        return {"ok": True, "safe_mode": bool(on)}

    # ---------- загрузки ----------

    def download_machine(self) -> Dict[str, Any]:
        from ..translation import machine

        def work():
            try:
                machine.install(lambda m, f=None: self._emit({"type": "download", "task": "machine",
                                                              "message": m, "fraction": f}), self._cancel)
                self._emit({"type": "download", "task": "machine", "done": True, "final": True,
                            "message": "Модель установлена"})
            except Exception as exc:  # noqa: BLE001
                self._emit({"type": "download", "task": "machine", "error": _err(exc), "final": True})
        return self._run_task("download", work)

    def download_local(self, preset_id: str) -> Dict[str, Any]:
        from .. import net
        from ..translation import local_llm

        def work():
            task = f"local:{preset_id}"
            report = (lambda m, f=None: self._emit({"type": "download", "task": task, "message": m, "fraction": f}))
            note = (lambda m: self._emit({"type": "download", "task": task, "note": m, "final": True}))
            try:
                local_llm.install_runtime(report, self._cancel, notes=note)
                local_llm.install_model(preset, report, self._cancel, notes=note)
                self._emit({"type": "download", "task": task, "done": True, "final": True,
                            "message": "Модель установлена"})
            except Exception as exc:  # noqa: BLE001
                log.warning("загрузка %s не удалась: %s", task, exc)
                partial = net.partial_bytes(local_llm.model_path(preset))
                self._emit({"type": "download", "task": task, "error": _err(exc), "final": True,
                            "cancelled": exc.__class__.__name__ == "Cancelled", "partial": partial,
                            "log": str(net.download_log()), "urls": preset.urls})
        preset = local_llm.find_preset(preset_id)
        if preset is None:
            return {"ok": False, "error": "Неизвестная модель."}
        return self._run_task("download", work)

    def import_local_model(self, preset_id: str) -> Dict[str, Any]:
        """Поставить из файла, скачанного вручную (браузером, у друга, с флешки): модель .gguf или архив
        llama.cpp (.zip/.tar.gz) — если GitHub из программы не открывается, а модель уже есть или скачается."""
        import webview
        from ..translation import local_llm
        preset = local_llm.find_preset(preset_id)
        if preset is None:
            return {"ok": False, "error": "Неизвестная модель."}
        res = self._window.create_file_dialog(webview.FileDialog.OPEN, file_types=(
            "Модель GGUF или архив llama.cpp (*.gguf;*.zip;*.tar.gz)", "Все файлы (*.*)"))
        if not res:
            return {"ok": False}
        src = Path(res[0])
        runtime_archive = src.name.lower().endswith((".zip", ".tar.gz", ".tgz"))

        def work():
            task = f"local:{preset_id}"
            report = (lambda m, f=None: self._emit({"type": "download", "task": task, "message": m, "fraction": f}))
            try:
                note = (lambda m: self._emit({"type": "download", "task": task, "note": m, "final": True}))
                if runtime_archive:
                    local_llm.import_runtime(src, report)
                    local_llm.install_model(preset, report, self._cancel, notes=note)
                else:
                    local_llm.import_model(preset, src, report, self._cancel)
                local_llm.install_runtime(report, self._cancel, notes=note)
                self._emit({"type": "download", "task": task, "done": True, "final": True,
                            "message": "Модель установлена"})
            except Exception as exc:  # noqa: BLE001
                self._emit({"type": "download", "task": task, "error": _err(exc), "final": True,
                            "cancelled": exc.__class__.__name__ == "Cancelled"})
        return self._run_task("download", work)

    def open_download_log(self) -> None:
        from .. import net
        f = net.download_log()
        if f.is_file():
            _open_path(f)
        else:
            _open_path(paths.logs_dir())

    def cancel_task(self) -> None:
        self._cancel.set()

    def models_overview(self) -> Dict[str, Any]:
        from ..translation import local_llm, machine
        items = [{"kind": "machine", "id": "machine",
                  "title": "Машинный переводчик (OPUS-MT en→ru)" if machine.big_installed()
                  else "Машинный переводчик (Argos en→ru)",
                  "installed": machine.is_installed(),
                  "bytes": sum(_dir_size(d) for d in machine.model_dirs())}]
        from ..translation import hymt
        for p in [hymt.PRESET, *local_llm.PRESETS]:
            title = f"Машинный переводчик {p.title} (33 языка)" if p is hymt.PRESET else p.title
            items.append({"kind": "local", "id": p.id, "title": title, "installed": local_llm.model_installed(p),
                          "bytes": _dir_size(local_llm.model_path(p)) if local_llm.model_installed(p) else 0,
                          "download_gb": p.size_gb})
        items.append({"kind": "runtime", "id": "llama.cpp", "title": "llama.cpp (движок нейросети)",
                      "installed": local_llm.server_exe() is not None, "bytes": _dir_size(local_llm.runtime_dir())})
        cache = paths.cache_dir() / "translations.db"
        return {"items": items, "memory_bytes": _dir_size(cache), "data_dir": str(paths.app_home())}

    def delete_model(self, kind: str, model_id: str) -> Dict[str, Any]:
        import shutil
        from ..translation import local_llm, machine
        if self._task is not None and self._task.is_alive():
            return {"ok": False, "error": "Сначала дождитесь окончания текущей операции."}
        if kind == "machine":
            machine.remove()
        elif kind == "local" and local_llm.find_preset(model_id) is not None:
            local_llm.remove_model(local_llm.find_preset(model_id))
        elif kind == "runtime":
            shutil.rmtree(local_llm.runtime_dir(), ignore_errors=True)
            shutil.rmtree(local_llm.runtime_dir().with_name("llama.cpp-cpu"), ignore_errors=True)
        return {"ok": True}

    def clear_memory(self) -> Dict[str, Any]:
        db = paths.cache_dir() / "translations.db"
        for suffix in ("", "-wal", "-shm"):
            Path(str(db) + suffix).unlink(missing_ok=True)
        return {"ok": True}

    # ---------- русификация ----------

    def progress_check(self, options: Dict[str, Any]) -> Dict[str, Any]:
        """Спросить ли перед запуском, что делать с уже переведённым: игра переводилась другим
        способом или моделью. Без вопроса программа переводила всё заново, молча — прогресс,
        сделанный «крутой» моделью, пропадал при переходе на модель полегче."""
        from ..core.pipeline import project_dir
        from ..core.universal import TranslationProject
        from ..translation import create_translator
        game = (options or {}).get("game_dir") or ""
        if not game or not Path(game).is_dir():
            return {"ask": False}
        try:
            proj = TranslationProject.load(project_dir(Path(game)))
            st = proj.stats()
        except Exception:  # noqa: BLE001 — игра ещё не переводилась
            return {"ask": False}
        old = str(proj.meta.get("translator") or "")
        done = int(st.get("translated", 0)) + int(st.get("approved", 0))
        if not old or not done:
            return {"ask": False}
        opts = dict(self._cfg)
        opts.update(options or {})
        mode = opts.get("mode") or "machine"
        if mode == "cloud":
            opts["api_key"] = self._key(opts.get("cloud_provider", ""), (options or {}).get("api_key", ""))
        try:
            translator = create_translator(mode, opts, Path(game).name)
            src = proj.meta.get("source_lang") or "en"
            if not translator.supports(src) and (alt := getattr(translator, "for_language", None)):
                translator = alt(src) or translator
        except Exception:  # noqa: BLE001 — не настроен (нет ключа, модели): ошибку покажет сам запуск
            return {"ask": False}
        new = f"{type(translator).__name__}:{translator.cache_id}"
        if new == old:
            return {"ask": False}
        return {"ask": True, "done": done, "total": int(st.get("total", 0)), "old": _translator_title(old),
                "new": _translator_title(new)}

    def start(self, options: Dict[str, Any]) -> Dict[str, Any]:
        from ..core.pipeline import Pipeline, PipelineOptions
        from ..translation import create_translator

        game = (options or {}).get("game_dir") or self._cfg.get("game_dir", "")
        if not game or not Path(game).is_dir():
            return {"ok": False, "error": "Выберите папку с игрой."}
        mode = options.get("mode") or self._cfg.get("mode", "machine")
        opts = dict(self._cfg)
        opts.update(options or {})
        if mode == "cloud":
            opts["api_key"] = self._key(opts.get("cloud_provider", ""), options.get("api_key", ""))
        font = opts.get("font_path") or ""

        def work():
            self._emit({"type": "run_started", "game": game, "mode": mode})
            try:
                translator = create_translator(mode, opts, Path(game).name)
                from ..core.pipeline import describe_found
                safe = options.get("safe_mode")
                pipeline = Pipeline(translator, PipelineOptions(font_path=Path(font) if font else None,
                                                                reuse_translations=bool(options.get("reuse")),
                                                                safe_mode=None if safe is None else bool(safe)),
                                    on_event=self._emit, cancel=self._cancel)
                result = pipeline.run(Path(game))
                self._library.refresh_status(game)
            except Exception as exc:  # noqa: BLE001
                log.exception("Русификация упала")
                self._emit({"type": "run_finished", "final": True, "success": False, "errors": [_err(exc)],
                            "warnings": [], "instructions": [], "stats": {}})
                return
            self._emit({
                "type": "run_finished", "final": True, "success": result.success, "cancelled": result.cancelled,
                "engine": result.engine_title, "errors": result.errors, "warnings": result.warnings,
                "instructions": result.instructions, "injected": result.injected, "game": game,
                "live": result.live, "launch_options": result.launch_options,
                "stats": {"total": result.total_lines, "translated": result.translated_lines,
                          "failed": result.failed_lines, "skipped": result.skipped_lines,
                          "static_strings": result.static_strings, "pending": result.pending_lines,
                          "memory": result.from_memory, "unique": result.found.get("unique", 0),
                          "words": result.found.get("words", 0), "files": result.found.get("files", 0)},
                "found": describe_found(result.found) if result.found else "",
            })
        return self._run_task("run", work)

    def preview(self, options: Dict[str, Any]) -> Dict[str, Any]:
        """Пробный перевод 20 строк игры выбранным способом — до русификации, игра не меняется (итог — событием
        ``preview_done``). ``round`` — другая выборка строк («Другие строки»)."""
        from ..core.pipeline import Pipeline, PipelineOptions
        from ..translation import create_translator
        from ..translation.base import TranslatorError
        game = (options or {}).get("game_dir") or self._cfg.get("game_dir", "")
        if not game or not Path(game).is_dir():
            return {"ok": False, "error": "Выберите папку с игрой."}
        mode = options.get("mode") or self._cfg.get("mode", "machine")
        opts = dict(self._cfg)
        opts.update(options or {})
        if mode == "cloud":
            opts["api_key"] = self._key(opts.get("cloud_provider", ""), options.get("api_key", ""))
        round_ = int(options.get("round") or 0)

        def relay(ev: Dict[str, Any]) -> None:
            msg = ev.get("title") if ev.get("type") == "stage" else ev.get("message")
            if msg and ev.get("type") in ("stage", "status", "progress"):
                self._emit({"type": "preview_status", "message": msg})

        def work():
            try:
                translator = create_translator(mode, opts, Path(game).name)
                res = Pipeline(translator, PipelineOptions(), on_event=relay, cancel=self._cancel).preview(
                    Path(game), count=20, offset=round_)
                self._emit(dict(res, type="preview_done", ok=True, final=True))
            except TranslatorError as exc:
                self._emit({"type": "preview_done", "ok": False, "error": str(exc), "final": True})
            except Exception as exc:  # noqa: BLE001
                log.exception("Пробный перевод не удался")
                self._emit({"type": "preview_done", "ok": False, "error": _err(exc), "final": True})
        return self._run_task("preview", work)

    # ---------- обновления ----------

    def check_update(self, force: bool = False) -> Dict[str, Any]:
        from .. import updates
        info = updates.check(self._cfg, russificator.__version__, force=bool(force))
        settings.save(self._cfg)
        info["one_click"] = sys.platform != "win32" and paths.is_frozen()
        return info

    def update_now(self) -> Dict[str, Any]:
        """Linux и Steam Deck: поставить новую версию установщиком и закрыть программу (он откроет новую)."""
        from .. import updates
        if self._task is not None and self._task.is_alive():
            return {"ok": False, "error": "Дождитесь окончания текущей операции."}
        res = updates.linux_update(dict(self._cfg.get("update_latest") or {}))
        if res.get("ok"):
            threading.Timer(1.5, lambda: os._exit(0)).start()
        return res

    # ---------- живой перевод (оверлей поверх любой игры) ----------

    def _live_call(self, path: str, timeout: float = 0.6) -> Optional[Dict[str, Any]]:
        import urllib.request
        from ..overlay import STATUS_PORT
        try:
            req = urllib.request.Request(f"http://127.0.0.1:{STATUS_PORT}{path}", method="POST"
                                         if path != "/status" else "GET")
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))   # локально — мимо прокси
            with opener.open(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        except Exception:  # noqa: BLE001
            return None

    def overlay_status(self) -> Dict[str, Any]:
        from ..overlay import win32
        st = self._live_call("/status") or {"running": False}
        cfg = settings.read()
        st["settings"] = {k: cfg.get(k) for k in ("live_enabled", "live_autostart", "live_mode", "live_font_scale",
                                                  "live_opacity", "live_always", "live_never", "live_deep")}
        st["autostart"] = win32.autostart_command() is not None
        st["windows"] = sys.platform == "win32"
        return st

    def overlay_start(self, quiet: bool = False) -> Dict[str, Any]:
        """Включить живой перевод: запустить процесс оверлея (он живёт в трее).
        ``quiet`` — без всплывающей подсказки в трее (запуск вместе с программой)."""
        from ..core import launcher
        self._cfg["live_enabled"] = True
        settings.save(self._cfg)
        if self._live_call("/status"):
            return {"ok": True}
        if sys.platform != "win32":
            return {"ok": False, "error": "Живой перевод работает только в Windows."}
        exe, args, workdir = launcher._program()
        try:
            subprocess.Popen([exe, *args, "--overlay"] + (["--quiet"] if quiet else []), cwd=workdir,
                             creationflags=getattr(subprocess, "DETACHED_PROCESS", 0) | 0x08000000)
        except OSError as exc:
            return {"ok": False, "error": f"Не удалось запустить живой перевод: {exc}"}
        return {"ok": True}

    def overlay_stop(self) -> Dict[str, Any]:
        self._cfg["live_enabled"] = False
        settings.save(self._cfg)
        self._live_call("/quit")
        return {"ok": True}

    def overlay_cmd(self, cmd: str) -> Dict[str, Any]:
        """Команда запущенному оверлею: toggle | now | region_clear | mark?list=… | pause?on=…"""
        if cmd.split("?")[0] not in ("toggle", "now", "region_clear", "mark", "pause"):
            return {"ok": False}
        return self._live_call("/" + cmd) or {"ok": False, "error": "Живой перевод не запущен."}

    def overlay_settings(self, partial: Dict[str, Any]) -> Dict[str, Any]:
        keys = ("live_mode", "live_font_scale", "live_opacity", "live_always", "live_never", "live_deep")
        partial = {k: v for k, v in (partial or {}).items() if k in keys}
        self._cfg.update(partial)
        settings.save(self._cfg)
        self._live_call("/reload")
        return {"ok": True}

    def overlay_autostart(self, on: bool) -> Dict[str, Any]:
        from ..core import launcher
        from ..overlay import win32
        exe, args, _ = launcher._program()
        cmd = subprocess.list2cmdline([exe, *args, "--overlay", "--quiet"]) if on else None
        ok = win32.set_autostart(cmd)
        self._cfg["live_autostart"] = bool(on) and ok
        settings.save(self._cfg)
        return {"ok": ok, "error": "" if ok else "Не удалось изменить автозапуск Windows."}

    def overlay_install_ocr(self) -> Dict[str, Any]:
        """Поставить распознавание английского (компонент Windows, нужны права администратора)."""
        if sys.platform != "win32":
            return {"ok": False, "error": "Только для Windows."}
        import ctypes
        from ..overlay.ocr import install_language_command
        params = f'-NoProfile -ExecutionPolicy Bypass -Command "{install_language_command()}"'
        rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", "powershell.exe", params, None, 1)
        if rc <= 32:
            return {"ok": False, "error": "Установка отменена."}
        return {"ok": True}

    def overlay_restart(self) -> Dict[str, Any]:
        """Перезапустить оверлей (например, после установки распознавания)."""
        self._live_call("/quit")
        for _ in range(20):
            if not self._live_call("/status", timeout=0.2):
                break
            time.sleep(0.15)
        return self.overlay_start()

    # ---------- мои игры ----------

    def library(self, refresh: bool = False) -> Dict[str, Any]:
        """Список игр из кэша; поиск в фоне — если попросили или список старше суток."""
        snap = self._library.snapshot(self._cfg)
        if refresh or not snap["games"] or time.time() - snap["scanned_at"] > 24 * 3600:
            self._library.scan(self._cfg)
            snap["scanning"] = True
        return snap

    def library_status(self, path: str) -> Dict[str, Any]:
        """Перечитать состояние игры с диска (открыли её карточку); окну уходит ``game_status``."""
        return {"ok": True, "game": self._library.refresh_status(path)}

    def library_add(self, path: str = "") -> Dict[str, Any]:
        """Добавить игру вручную (папка — корень игры)."""
        if not path:
            path = self.pick_folder() or ""
        if not path:
            return {"ok": False}
        p = Path(path)
        if not p.is_dir():
            return {"ok": False, "error": "Папка не найдена."}
        from ..library import find_root
        root = find_root(p)
        if root is not None and (root in p.parents or root.parent == p):
            p = root                            # выбрали папку внутри игры или над ней — берём корень игры
        from ..library import _norm
        key = _norm(p)
        manual = [m for m in self._cfg.get("library_manual") or [] if _norm(Path(m)) != key] + [str(p)]
        hidden = [h for h in self._cfg.get("library_hidden") or [] if _norm(Path(h)) != key]
        self._cfg.update(library_manual=manual, library_hidden=hidden)
        settings.save(self._cfg)
        return {"ok": True, "game": self._library.add(str(p))}

    def library_forget(self, path: str) -> Dict[str, Any]:
        """Убрать вручную добавленную папку совсем (не игра, ошиблись папкой)."""
        from ..library import _norm
        key = _norm(Path(path))
        for k in ("library_manual", "library_hidden"):
            self._cfg[k] = [m for m in self._cfg.get(k) or [] if _norm(Path(m)) != key]
        settings.save(self._cfg)
        self._library.forget(path)
        return {"ok": True}

    def library_hide(self, path: str) -> Dict[str, Any]:
        """Скрыть игру: она уходит во вкладку «Скрытые» (и вручную добавленная тоже — её папка
        остаётся в списке, чтобы игру можно было вернуть одной кнопкой, без поиска папки)."""
        from ..library import _norm
        key = _norm(Path(path))
        hidden = [h for h in self._cfg.get("library_hidden") or [] if _norm(Path(h)) != key]
        self._cfg["library_hidden"] = hidden + [str(Path(path))]
        settings.save(self._cfg)
        return {"ok": True}

    def library_unhide(self, path: str) -> Dict[str, Any]:
        from ..library import _norm
        key = _norm(Path(path))
        self._cfg["library_hidden"] = [h for h in self._cfg.get("library_hidden") or [] if _norm(Path(h)) != key]
        settings.save(self._cfg)
        return {"ok": True}

    def library_cover(self, path: str, reset: bool = False) -> Dict[str, Any]:
        """Своя обложка игры (выбрать картинку) или вернуть обычную (``reset``)."""
        from ..library import _norm
        from .games import cover_data, covers_dir, save_cover
        key = _norm(Path(path))
        covers = {p: f for p, f in (self._cfg.get("library_covers") or {}).items() if _norm(Path(p)) != key}
        old = [f for p, f in (self._cfg.get("library_covers") or {}).items() if _norm(Path(p)) == key]
        data = ""
        if not reset:
            import webview
            res = self._window.create_file_dialog(
                webview.FileDialog.OPEN,
                file_types=("Картинки (*.jpg;*.jpeg;*.png;*.webp;*.bmp;*.gif)", "Все файлы (*.*)"))
            if not res:
                return {"ok": False}
            try:
                name = save_cover(Path(res[0]), Path(path))
            except (ValueError, OSError) as exc:
                return {"ok": False, "error": str(exc)}
            covers[str(Path(path))] = name
            data = cover_data(name)
        else:
            for f in old:
                (covers_dir() / f).unlink(missing_ok=True)
        self._cfg["library_covers"] = covers
        settings.save(self._cfg)
        return {"ok": True, "cover": data}

    def library_folders(self) -> List[str]:
        return list(self._cfg.get("library_folders") or [])

    def library_add_folder(self) -> Dict[str, Any]:
        d = self.pick_folder()
        if not d:
            return {"ok": False}
        folders = [f for f in self._cfg.get("library_folders") or [] if Path(f) != Path(d)] + [d]
        self._cfg["library_folders"] = folders
        settings.save(self._cfg)
        self._library.scan(self._cfg)
        return {"ok": True, "folders": folders}

    def library_remove_folder(self, path: str) -> Dict[str, Any]:
        self._cfg["library_folders"] = [f for f in self._cfg.get("library_folders") or [] if f != path]
        settings.save(self._cfg)
        return {"ok": True, "folders": self._cfg["library_folders"]}

    def game_cover(self, appid: str) -> str:
        """Обложка Steam из локального кэша как data-URL (если в сети её не достать)."""
        import base64
        from .games import steam_cover_file
        f = steam_cover_file(appid)
        if f is None:
            return ""
        try:
            return "data:image/jpeg;base64," + base64.b64encode(f.read_bytes()).decode("ascii")
        except OSError:
            return ""

    def play_game(self, path: str, appid: str = "") -> Dict[str, Any]:
        """Запустить игру: Steam-игру — через Steam, остальное — exe (IL2CPP с доводкой — через --play)."""
        from .. import library as lib
        from ..engines.unity import xunity
        game = Path(path)
        if not (appid and appid.isdigit()) and sys.platform != "win32":
            appid = lib.steam_appid_for(game)
        if appid and appid.isdigit():
            try:
                _open_url(f"steam://rungameid/{appid}")
                return {"ok": True}
            except Exception:  # noqa: BLE001
                pass
        plugins = game / "BepInEx" / "plugins"
        has_plugin = (plugins / xunity.PLUGIN).is_file() or (plugins / xunity.PLUGIN_IL2CPP).is_file()
        if xunity.is_installed(game) and not has_plugin:   # доводку без плагина запускает режим --play
            from ..core import launcher
            exe, args, workdir = launcher.play_command()
            try:
                subprocess.Popen([exe, *args, str(game)], cwd=workdir)
                return {"ok": True}
            except OSError:
                pass
        exe = self._game_exe(game) if game.is_dir() else None
        exe = exe or lib.main_exe(game)
        if exe is None:
            return {"ok": False, "error": "Не найден .exe игры — запустите её вручную."}
        if sys.platform != "win32" and exe.suffix.lower() == ".exe":
            return {"ok": False, "error": LINUX_EXE}
        try:
            subprocess.Popen([str(exe)], cwd=str(exe.parent))
        except OSError as exc:
            return {"ok": False, "error": f"Не удалось запустить игру: {exc}"}
        return {"ok": True}

    # ---------- установка готового русификатора (архив) ----------

    def import_open(self, path: str = "") -> Dict[str, Any]:
        """Открыть архив-русификатор: что внутри и где игра."""
        from ..core.package import PackageError, check_game, find_game, open_package
        if not path:
            import webview
            res = self._window.create_file_dialog(webview.FileDialog.OPEN,
                                                  file_types=("Русификатор (*.zip)", "Все файлы (*.*)"))
            path = res[0] if res else ""
        if not path:
            return {"ok": False}
        try:
            pkg = open_package(Path(path))
        except PackageError as exc:
            return {"ok": False, "error": str(exc)}
        try:
            cands = find_game(pkg)
            game = next((c for c in cands if check_game(pkg, c).ok), None)
            chk = check_game(pkg, game) if game else None
            st = pkg.info.get("stats") if isinstance(pkg.info.get("stats"), dict) else {}
            # архив чужой: в окно — только строки и числа (разметку из них окно экранирует само)
            return {"ok": True, "path": path, "title": str(pkg.title),
                    "engine": str(pkg.game.get("engine_title") or pkg.engine),
                    "translator": str(pkg.info.get("translator", "")), "translated": _count(st.get("translated")),
                    "total": _count(st.get("total")), "created": str(pkg.info.get("created", "")),
                    "game": str(game) if game else "", "check": chk.message if chk else "",
                    "exact": bool(chk and chk.exact)}
        finally:
            pkg.close()

    def import_check(self, pkg_path: str, game_dir: str) -> Dict[str, Any]:
        from ..core.package import PackageError, check_game, open_package
        try:
            pkg = open_package(Path(pkg_path))
        except PackageError as exc:
            return {"ok": False, "error": str(exc)}
        try:
            chk = check_game(pkg, Path(game_dir))
            return {"ok": chk.ok, "exact": chk.exact, "message": chk.message}
        finally:
            pkg.close()

    def import_install(self, pkg_path: str, game_dir: str) -> Dict[str, Any]:
        from ..core.package import PackageError, install_package, open_package

        def work():
            status = (lambda m, f=None: self._emit({"type": "import", "message": m, "fraction": f}))
            try:
                pkg = open_package(Path(pkg_path))
                try:
                    res = install_package(pkg, Path(game_dir), status=status)
                finally:
                    pkg.close()
                self._library.refresh_status(game_dir)
                self._emit(dict(res, type="import_done", ok=True, game=game_dir, final=True))
            except PackageError as exc:
                self._emit({"type": "import_done", "ok": False, "error": str(exc), "final": True})
            except Exception as exc:  # noqa: BLE001
                log.exception("Установка архива упала")
                self._emit({"type": "import_done", "ok": False, "error": _err(exc), "final": True})
        return self._run_task("import", work)

    # ---------- архив-русификатор «для друзей» ----------

    def export_defaults(self) -> Dict[str, Any]:
        from ..core import launcher
        d = self._cfg.get("export_dir") or ""
        if not d or not Path(d).is_dir():
            desk = launcher.desktop_dir()
            d = str(desk) if desk else str(Path.home())
        return {"dir": d, "credit": self._cfg.get("export_credit", True) is not False}

    def pick_export_dir(self) -> Optional[str]:
        d = self.pick_folder()
        if d:
            self._cfg["export_dir"] = d
            settings.save(self._cfg)
        return d

    def export_package(self, path: str, out_dir: str, credit: bool = True) -> Dict[str, Any]:
        from ..core.package import PackageError, export_package
        game = Path(path or self._cfg.get("game_dir", ""))
        if not game.is_dir():
            return {"ok": False, "error": "Сначала выберите папку с игрой."}
        self._cfg["export_credit"] = bool(credit)
        if out_dir:
            self._cfg["export_dir"] = out_dir
        settings.save(self._cfg)
        target = Path(out_dir or self.export_defaults()["dir"])

        def work():
            status = (lambda m, f=None: self._emit({"type": "export", "message": m, "fraction": f}))
            try:
                res = export_package(game, target, credit=bool(credit), status=status, cancel=self._cancel)
                self._emit(dict(res, type="export_done", ok=True, final=True))
            except PackageError as exc:
                self._emit({"type": "export_done", "ok": False, "error": str(exc), "final": True})
            except Exception as exc:  # noqa: BLE001
                log.exception("Архив не создан")
                self._emit({"type": "export_done", "ok": False, "error": _err(exc), "final": True})
        return self._run_task("export", work)

    def reveal(self, path: str) -> None:
        """Показать файл в проводнике (выделенным)."""
        p = Path(path)
        if sys.platform == "win32" and p.exists():
            subprocess.Popen(["explorer", "/select,", str(p)])
        elif p.exists():
            _open_path(p.parent if p.is_file() else p)

    # ---------- живой перевод (Unity) ----------

    def live_state(self) -> Dict[str, Any]:
        srv = self._live
        return {"running": bool(srv and srv.running), "count": srv.count if srv else 0}

    def start_live(self) -> Dict[str, Any]:
        """Запустить сервер живого перевода выбранным способом (для XUnity в игре)."""
        from ..engines.unity.xunity import LIVE_PORT
        from ..translation import create_translator
        from ..translation.live_server import LiveServer
        from ..translation.memory import TranslationMemory

        if self._live is not None and self._live.running:
            return {"ok": True}
        mode = self._cfg.get("mode", "machine")
        opts = dict(self._cfg)
        if mode == "cloud":
            opts["api_key"] = self._key(opts.get("cloud_provider", ""))
        game = self._cfg.get("game_dir", "")

        def work():
            status = (lambda m, f=None: self._emit({"type": "live_status", "message": m, "fraction": f}))
            try:
                translator = create_translator(mode, opts, Path(game).name if game else "")
                translator.prepare(status, self._live_cancel)
                memory = TranslationMemory(paths.cache_dir() / "translations.db")
                srv = LiveServer(translator, memory, on_event=self._emit)
                try:
                    srv.start(LIVE_PORT)
                except OSError:
                    srv.stop()
                    raise RuntimeError(f"Порт {LIVE_PORT} занят — живой перевод уже запущен "
                                       "в другой копии программы.")
                self._live = srv
                self._emit({"type": "live_status", "running": True, "final": True,
                            "message": "Живой перевод включён — можно играть"})
            except Exception as exc:  # noqa: BLE001
                log.exception("Живой перевод не запустился")
                self._emit({"type": "live_status", "running": False, "final": True, "error": _err(exc)})

        self._live_cancel = threading.Event()
        threading.Thread(target=work, name="live", daemon=True).start()
        return {"ok": True}

    def stop_live(self) -> Dict[str, Any]:
        self._live_cancel.set()
        if self._live is not None:
            self._live.stop()
            self._live = None
        self._emit({"type": "live_status", "running": False, "final": True, "message": "Живой перевод выключен"})
        return {"ok": True}

    def launch_game(self, path: str = "") -> Dict[str, Any]:
        game = Path(path or self._cfg.get("game_dir", ""))
        if sys.platform != "win32":
            return self.play_game(str(game))
        exe = self._game_exe(game) if game.is_dir() else None
        if exe is None:
            return {"ok": False, "error": "Не найден .exe игры — запустите её вручную."}
        try:
            subprocess.Popen([str(exe)], cwd=str(exe.parent))
        except OSError as exc:
            return {"ok": False, "error": f"Не удалось запустить игру: {exc}"}
        return {"ok": True}

    def desktop_shortcut(self, path: str = "") -> Dict[str, Any]:
        """Ярлык на рабочем столе: игра сразу с живым переводом (режим --play)."""
        if sys.platform != "win32":
            return {"ok": False, "error": "Живой перевод поверх игры пока есть только в Windows."}
        from ..core import launcher
        game = Path(path or self._cfg.get("game_dir", ""))
        if not game.is_dir():
            return {"ok": False, "error": "Сначала выберите папку с игрой."}
        exe = self._game_exe(game)
        title = exe.stem if exe else game.name
        lnk = launcher.desktop_shortcut(game, exe, title)
        if lnk is None:
            return {"ok": False, "error": "Не удалось создать ярлык на рабочем столе."}
        return {"ok": True, "name": lnk.stem}

    @staticmethod
    def _game_exe(game: Path) -> Optional[Path]:
        from .. import play
        return play._game_exe(game)

    def translation_report(self, path: str) -> Dict[str, Any]:
        """Отчёт о переводе игры (markdown для чата/issue): откуда строки, что не перевелось, что досталось
        живому переводу, подозрительные переводы, шрифты (см. ``stand.py``)."""
        from .. import stand
        try:
            text = stand.build(Path(path))
        except Exception as exc:  # noqa: BLE001
            log.exception("Отчёт о переводе не собран")
            return {"ok": False, "error": _err(exc)}
        if not text:
            return {"ok": False, "error": "Игра ещё не русифицирована — отчёта нет."}
        return {"ok": True, "text": text}

    # ---------- таблица перевода ----------

    def table_export(self, path: str) -> Dict[str, Any]:
        """Таблица «оригинал — перевод» и словарь терминов (CSV для Excel) — в папку для архивов (рабочий стол)."""
        from ..core import table
        from ..core.pipeline import project_dir
        game = Path(path)
        try:
            res = table.export_table(project_dir(game), Path(self.export_defaults()["dir"]), game.name)
        except table.TableError as exc:
            return {"ok": False, "error": str(exc)}
        except Exception as exc:  # noqa: BLE001
            log.exception("Таблица перевода не выгружена")
            return {"ok": False, "error": _err(exc)}
        self.reveal(res["table"])
        return dict(res, ok=True)

    def table_import(self, path: str) -> Dict[str, Any]:
        """Загрузить исправленную таблицу перевода (или словарь терминов) в проект игры."""
        import webview
        from ..core import table
        from ..core.pipeline import project_dir
        picked = self._window.create_file_dialog(webview.FileDialog.OPEN,
                                                 file_types=("Таблица CSV (*.csv;*.tsv;*.txt)",))
        if not picked:
            return {"ok": False, "cancelled": True}
        try:
            res = table.import_table(project_dir(Path(path)), Path(picked[0]))
        except table.TableError as exc:
            return {"ok": False, "error": str(exc)}
        except Exception as exc:  # noqa: BLE001
            log.exception("Таблица перевода не загружена")
            return {"ok": False, "error": _err(exc)}
        return dict(res, ok=True)

    # ---------- полнота перевода (Unity) ----------

    def coverage_last(self, path: str) -> Dict[str, Any]:
        """Последний отчёт о полноте перевода и сколько строк найдено во время игры сейчас."""
        from ..core.pipeline import project_dir
        from ..engines.unity import coverage
        game = Path(path)
        work = project_dir(game)
        return {"ok": True, "report": coverage.last_report(work), "missed": len(coverage.missed(game, work))}

    def coverage_check(self, path: str) -> Dict[str, Any]:
        """Найти, где в файлах игры лежат строки, пропущенные при русификации (фоном; итог — событием)."""
        from ..core.pipeline import project_dir
        from ..engines.unity import coverage
        game = Path(path)
        if not game.is_dir():
            return {"ok": False, "error": "Папка игры не найдена."}

        def work():
            status = (lambda m, f=None: self._emit({"type": "coverage", "message": m, "fraction": f}))
            try:
                rep = coverage.diagnose(game, project_dir(game), status)
                self._emit({"type": "coverage_done", "ok": True, "report": rep, "final": True})
            except Exception as exc:  # noqa: BLE001
                log.exception("Проверка полноты не удалась")
                self._emit({"type": "coverage_done", "ok": False, "error": _err(exc), "final": True})
        return self._run_task("coverage", work)

    def open_file(self, path: str) -> None:
        p = Path(path)
        if p.is_file():
            _open_path(p)

    def restore(self, path: str) -> Dict[str, Any]:
        from ..core.restore import restore_backups
        if self._task is not None and self._task.is_alive():
            return {"ok": False, "error": "Дождитесь окончания текущей операции."}
        try:   # найденное во время игры — в проект: откат удалит его вместе с файлами русификатора
            from ..core.pipeline import project_dir
            from ..engines.unity import coverage
            coverage.harvest(Path(path), project_dir(Path(path)))
        except Exception as exc:  # noqa: BLE001
            log.warning("найденное во время игры не сохранено: %s", exc)
        try:
            count, notes = restore_backups(Path(path))
            self._library.refresh_status(path)
            return {"ok": bool(count), "notes": notes}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "notes": [f"Откат не удался: {exc}"]}


def _err(exc: Exception) -> str:
    if exc.__class__.__name__ == "Cancelled":
        return "Отменено."
    return str(exc) or exc.__class__.__name__


def _fresh_webview_cache(storage: Path) -> None:
    """Интерфейс всегда открывается по одному адресу (pywebview: 127.0.0.1:42001), и WebView2 может
    показать закэшированные страницы прошлой версии программы. После обновления кэш сбрасывается."""
    import hashlib
    import shutil
    stamp = storage / "ui-version.txt"
    # index.html собранного интерфейса ссылается на файлы с хэшем в имени: закэшированная старая
    # страница искала бы файлы, которых уже нет, — сравниваем по её содержимому
    index = WEB / "index.html"
    ui = hashlib.sha1(index.read_bytes()).hexdigest()[:12] if index.is_file() else "0"
    current = f"{russificator.__version__} {ui}"
    try:
        if stamp.read_text(encoding="utf-8") == current:
            return
    except OSError:
        pass
    for sub in ("Cache", "Code Cache", "GPUCache", "Service Worker"):
        shutil.rmtree(storage / "EBWebView" / "Default" / sub, ignore_errors=True)
    try:
        stamp.write_text(current, encoding="utf-8")
    except OSError:
        pass


def _setup_logging() -> None:
    log_file = paths.logs_dir() / "russificator.log"
    try:                                       # журнал прошлого запуска не стираем — в нём бывает ответ
        if log_file.is_file() and log_file.stat().st_size:
            log_file.replace(log_file.with_name("russificator.prev.log"))
    except OSError:
        pass
    handler = logging.FileHandler(log_file, mode="w", encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.addHandler(handler)
    root.setLevel(logging.INFO)


def _message(title: str, text: str) -> None:
    """Сообщение без окна программы (оно не открылось): стандартное окно Windows, в Linux — zenity/kdialog."""
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, text, title, 0x10)
            return
        except Exception:  # noqa: BLE001
            pass
    else:
        import shutil
        for cmd in (["zenity", "--error", "--no-wrap", f"--title={title}", f"--text={text}"],
                    ["kdialog", "--title", title, "--error", text]):
            if shutil.which(cmd[0]):
                try:
                    subprocess.run(cmd, timeout=600, env=paths.system_env())
                    return
                except (OSError, subprocess.SubprocessError):
                    continue
    print(f"{title}: {text}", file=sys.stderr)


def _linux_gui() -> str:
    """Окно в Linux и на Steam Deck: Qt WebEngine (PySide6 в сборке программы — системный WebKit не нужен).

    В игровом режиме Deck (gamescope) окна приложений идут через XWayland — Qt сразу берёт его. Под root
    (WSL, контейнеры) Chromium внутри Qt не запускает песочницу — тогда она выключается."""
    os.environ.setdefault("QT_API", "pyside6")
    if os.environ.get("XDG_CURRENT_DESKTOP", "").lower() == "gamescope" or os.environ.get("GAMESCOPE_WAYLAND_DISPLAY"):
        os.environ.setdefault("QT_QPA_PLATFORM", "xcb")
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        os.environ.setdefault("QTWEBENGINE_DISABLE_SANDBOX", "1")
    # окно белое, если видеоускорение Chromium не работает (WSL: «ZINK: failed to choose pdev») — тогда
    # страница рисуется процессором; вручную — RUSSIFICATOR_NO_GPU=1 (действие в меню приложений)
    if os.environ.get("RUSSIFICATOR_NO_GPU") or _is_wsl():
        flags = os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS", "")
        if "--disable-gpu" not in flags:
            os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = (flags + " --disable-gpu").strip()
    return "qt"


def _is_wsl() -> bool:
    try:
        return "microsoft" in Path("/proc/version").read_text(errors="replace").lower()
    except OSError:
        return False


NO_WEBVIEW2 = (
    "Окну программы нужен бесплатный компонент Microsoft — «Edge WebView2 Runtime». Без него окно "
    "открывается в старом Internet Explorer и не работает: без оформления, кнопки не нажимаются.\n\n"
    "Установите WebView2 Runtime с сайта Microsoft (developer.microsoft.com/microsoft-edge/webview2) и "
    ".NET Framework 4.8, затем запустите программу снова.\n\n"
    "Программа рассчитана на Windows 10/11. На Windows 7 и 8.1 WebView2 есть только до версии 109, "
    "а живой перевод поверх игры там не работает.")


def _web_engine() -> str:
    """Чем pywebview нарисует окно: "edgechromium", "mshtml"…; "" — не узнать (тогда решит сам start).

    Без WebView2 Runtime (или .NET 4.6.2+) pywebview молча берёт Internet Explorer, где интерфейс
    программы не работает (Windows 7 из комментариев: «запускается и всё, дальше ничего не работает»).
    Модуль окна pywebview выбирает движок при импорте — тот же выбор потом сделает и ``webview.start``."""
    try:
        from webview.platforms import winforms
        return str(getattr(winforms, "renderer", ""))
    except Exception:  # noqa: BLE001
        return ""


def _web_mimetypes() -> None:
    """Типы файлов интерфейса для локального сервера окна.

    Интерфейс (frontend/, собран Vite) грузится модулями, а WebView2 не выполнит модуль, если сервер
    назовёт .js «text/plain». Python берёт типы из реестра Windows, где .js у некоторых перепрописан
    редакторами и средами разработки, — задаём правильные сами."""
    import mimetypes
    for ext, kind in ((".js", "text/javascript"), (".mjs", "text/javascript"), (".css", "text/css"),
                      (".woff2", "font/woff2"), (".woff", "font/woff"), (".svg", "image/svg+xml"),
                      (".json", "application/json")):
        mimetypes.add_type(kind, ext)


def _selftest(blocked: Optional[str] = None) -> int:
    """Проверка сборки без окна: все компоненты импортируются, ресурсы на месте.

    Результат пишется в logs/selftest.txt (у оконного exe нет консоли). ``blocked`` — файлы
    программы остались помеченными «из интернета» (см. :mod:`russificator.unblock`).
    """
    lines = [f"version {russificator.__version__}"]
    ok = blocked is None
    lines.append("ok   unblock" if ok else f"FAIL unblock: {blocked}")
    windows = sys.platform == "win32"
    common = ("webview", "ctranslate2", "sentencepiece", "UnityPy", "numpy", "PIL",
              "UnityPy.helpers.TypeTreeGenerator", "russificator.engines.unity.plugin",
              "russificator.engines.renpy.plugin", "russificator.engines.rpgmaker.plugin",
              "russificator.core.package", "russificator.library", "russificator.translation.hymt",
              "russificator.steamdeck", "ctranslate2.converters", "yaml")
    # живой перевод (оверлей, распознавание) — только Windows; в Linux окно — Qt WebEngine
    only = ("russificator.overlay.service", "russificator.overlay.ocr", "russificator.overlay.vision",
            "russificator.overlay.words", "russificator.overlay.pipeline", "russificator.overlay.paddle",
            "onnxruntime", "clr") if windows else ("webview.platforms.qt", "PySide6.QtWebEngineWidgets")
    for mod in common + only:
        try:
            __import__(mod)
            lines.append(f"ok   {mod}")
        except Exception as exc:  # noqa: BLE001
            ok = False
            lines.append(f"FAIL {mod}: {exc}")
    try:                                      # нейросетевое распознавание живого перевода запускается
        if windows:
            import numpy as np
            from ..overlay import paddle
            eng = paddle.PaddleOcr(gpu=False)
            eng.recognize_array(np.full((64, 256, 4), 255, np.uint8))
            lines.append("ok   ocr engine (PP-OCRv5)")
    except Exception as exc:  # noqa: BLE001
        ok = False
        lines.append(f"FAIL ocr engine: {exc}")
    from ..fonts.library import ensure_font
    from ..translation.glossary import ui_phrases
    resources = Path(__file__).resolve().parents[1] / "resources"
    for name, good in (("web/index.html", (WEB / "index.html").is_file()), ("font", ensure_font() is not None),
                       ("glossary", len(ui_phrases()) > 100),
                       ("unity plugin", (resources / "unity" / "Russificator.Unity.dll").is_file()),
                       ("unity plugin il2cpp", (resources / "unity" / "Russificator.Unity.IL2CPP.dll").is_file()),
                       ("rpgmaker plugin", (resources / "rpgmaker" / "Russificator.js").is_file()),
                       ("ocr script", (resources / "overlay" / "ocr.ps1").is_file() or not windows),
                       ("russian root ca", (resources / "certs" / "russian_trusted_root_ca.pem").is_file()),
                       ("installer", (resources / "installer" / "RussificatorSetup.exe").is_file()
                        or not paths.is_frozen())):
        ok &= good
        lines.append(("ok   " if good else "FAIL ") + name)
    lines.append("RESULT " + ("OK" if ok else "FAIL"))
    (paths.logs_dir() / "selftest.txt").write_text("\n".join(lines), encoding="utf-8")
    if sys.stdout is not None:
        print("\n".join(lines))
    return 0 if ok else 1


def run(argv=None) -> int:
    """Точка входа: окно программы.

    ``--selftest`` — проверка сборки без окна; ``--play <папка игры>`` — запустить
    игру с живым переводом без окна (так работает ярлык «Играть на русском»);
    ``--serve <папка игры> --pid <процесс>`` — живой перевод для уже запущенной
    игры (его запускает плагин русификатора внутри игры).
    """
    argv = list(argv or [])
    gui = _linux_gui() if sys.platform.startswith("linux") else None   # Qt выбирается до первого импорта
    # архив скачан из интернета: без этого .NET (окно, распознавание) не загрузится
    from .. import unblock
    blocked = unblock.ensure_unblocked()
    if "--selftest" in argv:
        return _selftest(blocked)
    if "--overlay" in argv:
        from ..overlay.service import run as run_overlay
        return run_overlay(argv)
    if "--add-to-steam" in argv:                # установщик для Steam Deck: программа в библиотеке Steam
        from .. import steamdeck
        i = argv.index("--add-to-steam")
        return steamdeck.main(argv[i + 1:i + 2])
    for flag in ("--play", "--serve"):
        if flag in argv:
            i = argv.index(flag)
            if i + 1 < len(argv):
                from .. import play
                pid = 0
                if flag == "--serve":
                    j = argv.index("--pid") if "--pid" in argv else -1
                    pid = int(argv[j + 1]) if 0 <= j < len(argv) - 1 and argv[j + 1].isdigit() else 0
                    if not pid:
                        return 2
                return play.run(argv[i + 1], pid)
    if sys.platform == "win32":
        from ..overlay import win32
        if not win32.single_instance("Local\\RussificatorGamesMainWindow"):
            hwnd = win32.find_program_window("Русификатор игр")   # окно уже открыто — показываем его
            if hwnd:
                win32.activate(hwnd)
            return 0
    _setup_logging()
    if blocked:
        logging.getLogger("russificator").error("файлы программы заблокированы Windows: %s", blocked)
        _message("Русификатор игр", blocked)
        return 1
    import webview
    if sys.platform == "win32" and _web_engine() == "mshtml":
        logging.getLogger("russificator").error("нет Microsoft Edge WebView2 Runtime — окно было бы "
                                                "в Internet Explorer")
        _message("Русификатор игр — нужен компонент WebView2", NO_WEBVIEW2)
        return 1
    _web_mimetypes()
    api = Api()
    window = webview.create_window(
        f"Русификатор игр {russificator.__version__}", url=str(WEB / "index.html"), js_api=api,
        width=1180, height=800, min_size=(960, 660), background_color="#050506")
    api._bind(window)

    # остановить перевод/загрузку; локальный сервер нейросети умрёт вместе с программой
    window.events.closing += api.begin_shutdown
    if api._cfg.get("live_enabled"):            # живой перевод был включён — поднимаем его вместе с программой
        threading.Thread(target=api.overlay_start, kwargs={"quiet": True}, daemon=True).start()
    storage = paths.sub("webview")
    _fresh_webview_cache(storage)
    try:
        kw: Dict[str, Any] = {"gui": gui} if gui else {}
        icon = Path(__file__).resolve().parents[1] / "resources" / "icon.png"
        if gui and icon.is_file():
            kw["icon"] = str(icon)
        webview.start(debug=bool(os.environ.get("RUSSIFICATOR_DEBUG")), http_server=True,
                      storage_path=str(storage), private_mode=False, **kw)
    except Exception as exc:  # noqa: BLE001
        logging.getLogger("russificator").exception("окно программы не открылось")
        if sys.platform != "win32":
            _message("Русификатор игр — окно не открылось",
                     f"{exc}\n\nОкну нужен Qt WebEngine из сборки программы: переустановите программу установщиком "
                     f"и запустите снова.\n\nПодробности — в журнале: {paths.logs_dir() / 'russificator.log'}")
            return 1
        _message("Русификатор игр — окно не открылось",
                 f"{exc}\n\nЧаще всего помогает установить (или обновить) «Microsoft Edge WebView2 Runtime» с "
                 "сайта Microsoft и .NET Framework 4.8, затем запустить программу снова.\n\n"
                 f"Подробности — в журнале: {paths.logs_dir() / 'russificator.log'}")
        return 1
    api.finish_shutdown()
    # Окно закрыто — процесс должен завершиться, даже если поток какой-нибудь библиотеки (перевод,
    # распознавание, .NET окна) не отпускает интерпретатор: обычный выход ждал бы его вечно.
    logging.shutdown()
    os._exit(0)


def main() -> None:
    sys.exit(run(sys.argv[1:]))


if __name__ == "__main__":
    main()
