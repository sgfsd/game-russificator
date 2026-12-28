"""Проверка обновлений программы: последний релиз на GitHub.

Раз в 12 часов (или по кнопке) программа спрашивает GitHub, какая версия
последняя. Если новее — в боковой панели появляется плашка «Вышла версия X».
Без интернета проверка молча пропускается. Ничего не скачивается само.
"""

from __future__ import annotations

import logging
import re
import subprocess
import sys
import time
from typing import Any, Dict, Optional, Tuple

from . import branding

log = logging.getLogger("russificator.updates")

API = f"https://api.github.com/repos/{branding.REPO}/releases/latest"
INTERVAL = 12 * 3600
#: Linux и Steam Deck: обновление — тот же установщик, что ставил программу (скачивается с релиза)
LINUX_INSTALLER = "russificator-install.sh"


def parse_version(v: str) -> Tuple[int, ...]:
    nums = re.findall(r"\d+", (v or "").split("-")[0].split("+")[0])
    return tuple(int(x) for x in nums[:4]) or (0,)


def is_newer(latest: str, current: str) -> bool:
    a, b = parse_version(latest), parse_version(current)
    n = max(len(a), len(b))
    # The default updater follows the stable channel only. An equal-numbered
    # final build is newer than a local prerelease of the same version.
    if "-" in str(latest).split("+", 1)[0]:
        return False
    a, b = a + (0,) * (n - len(a)), b + (0,) * (n - len(b))
    return a > b or (a == b and any(a) and "-" in str(current).split("+", 1)[0])


def latest_release(timeout: float = 8) -> Optional[Dict[str, Any]]:
    from . import net
    data = net.get_json(API, headers={"Accept": "application/vnd.github+json"}, timeout=timeout)
    if not isinstance(data, dict) or not data.get("tag_name"):
        return None
    want = ".zip" if sys.platform == "win32" else LINUX_INSTALLER
    asset = next((a for a in data.get("assets") or [] if str(a.get("name", "")).endswith(want)), None)
    return {"version": str(data["tag_name"]).lstrip("vV"), "url": data.get("html_url") or branding.RELEASES_URL,
            "download": (asset or {}).get("browser_download_url", ""), "notes": str(data.get("body") or "")[:1500],
            "name": str(data.get("name") or data["tag_name"])}


def check(cfg: Dict[str, Any], current: str, force: bool = False) -> Dict[str, Any]:
    """{"available": bool, "version", "url", …}; результат кэшируется в настройках (update_*)."""
    cached = cfg.get("update_latest") or {}
    fresh = time.time() - float(cfg.get("update_checked_at") or 0) < INTERVAL
    if not force and (fresh or cfg.get("check_updates") is False):
        info = dict(cached)
    else:
        try:
            info = latest_release() or {}
            cfg["update_latest"] = info
            cfg["update_checked_at"] = time.time()
        except Exception as exc:  # noqa: BLE001
            log.info("проверка обновлений: %s", exc)
            info = dict(cached)
            info["error"] = str(exc)
    info["available"] = bool(info.get("version")) and is_newer(str(info.get("version")), current)
    info["current"] = current
    return info


def linux_update(info: Dict[str, Any]) -> Dict[str, Any]:
    """Linux и Steam Deck: скачать установщик последней версии и запустить его отдельно от программы — он
    заменит папку программы и откроет новую версию (данные лежат отдельно и не трогаются). Программа после
    этого закрывается сама (окно вызывает это и выходит)."""
    from pathlib import Path
    from . import net, paths
    if sys.platform == "win32" or not paths.is_frozen():
        return {"ok": False, "error": "Обновление одной кнопкой есть в собранной программе для Linux."}
    url = info.get("download") or f"{branding.GITHUB_URL}/releases/latest/download/{LINUX_INSTALLER}"
    dest = paths.sub("tmp") / LINUX_INSTALLER
    try:
        net.download(net.with_github_mirrors([url]), dest)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"Не удалось скачать обновление: {exc}"}
    log_file = paths.logs_dir() / "update.log"
    try:
        with open(log_file, "w", encoding="utf-8") as out:
            subprocess.Popen(["bash", str(dest), "--no-steam"], stdin=subprocess.DEVNULL, stdout=out,
                             stderr=subprocess.STDOUT, start_new_session=True, cwd=str(Path.home()),
                             env=paths.system_env({"RUSSIFICATOR_UPDATING": "1"}))
    except OSError as exc:
        return {"ok": False, "error": f"Не удалось запустить обновление: {exc}"}
    return {"ok": True, "log": str(log_file)}
