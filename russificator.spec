# -*- mode: python ; coding: utf-8 -*-
# Сборка: pyinstaller russificator.spec  ->  dist/Russificator/Russificator(.exe) (папка целиком — дистрибутив)
#
# Windows: окно — WebView2 (pywebview + pythonnet), живой перевод поверх игр (onnxruntime-directml).
# Linux и Steam Deck: окно — Qt WebEngine из PySide6 (системный WebKit не нужен), живого перевода нет —
# всё, что нужно только Windows, в сборку не идёт.
import sys

from PyInstaller.utils.hooks import collect_all, collect_submodules

WINDOWS = sys.platform == "win32"

datas = [("russificator/resources", "russificator/resources"), ("russificator/ui/web", "russificator/ui/web")]
binaries = []
hiddenimports = collect_submodules("russificator")
packages = ["webview", "ctranslate2", "sentencepiece", "UnityPy", "TypeTreeGeneratorAPI", "texture2ddecoder",
            "etcpak", "astc_encoder", "fmod_toolkit", "archspec", "tpk_ar"]
if WINDOWS:
    packages += ["clr_loader", "pythonnet", "onnxruntime"]
for pkg in packages:
    try:
        d, b, h = collect_all(pkg)
        datas += d
        binaries += b
        hiddenimports += h
    except Exception:
        pass

excludes = ["tkinter", "matplotlib", "scipy", "pytest", "IPython"]
if WINDOWS:
    hiddenimports += ["clr", "yaml", "ctranslate2.converters"]
    excludes += ["PySide6", "shiboken6", "qtpy"]
else:
    # pywebview выбирает окно при запуске — модуль Qt и сам Qt WebEngine нужно взять явно
    hiddenimports += ["yaml", "ctranslate2.converters", "webview.platforms.qt", "qtpy",
                      "PySide6.QtCore", "PySide6.QtGui", "PySide6.QtWidgets", "PySide6.QtNetwork",
                      "PySide6.QtWebChannel", "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets"]
    excludes += ["clr", "pythonnet", "clr_loader", "onnxruntime", "webview.platforms.winforms",
                 "webview.platforms.edgechromium", "webview.platforms.mshtml", "webview.platforms.cef",
                 "PyQt5", "PyQt6", "PySide2",
                 # из Qt нужны только окно и WebEngine — остальное (3D, графики, мультимедиа…) не берём
                 "PySide6.Qt3DCore", "PySide6.Qt3DRender", "PySide6.Qt3DInput", "PySide6.Qt3DLogic",
                 "PySide6.Qt3DAnimation", "PySide6.Qt3DExtras", "PySide6.QtCharts", "PySide6.QtDataVisualization",
                 "PySide6.QtGraphs", "PySide6.QtMultimedia", "PySide6.QtMultimediaWidgets", "PySide6.QtSql",
                 "PySide6.QtTest", "PySide6.QtBluetooth", "PySide6.QtNfc", "PySide6.QtSensors",
                 "PySide6.QtSerialPort", "PySide6.QtSerialBus", "PySide6.QtRemoteObjects", "PySide6.QtScxml",
                 "PySide6.QtStateMachine", "PySide6.QtSpatialAudio", "PySide6.QtTextToSpeech", "PySide6.QtHttpServer",
                 "PySide6.QtDesigner", "PySide6.QtUiTools", "PySide6.QtHelp", "PySide6.QtPdf", "PySide6.QtPdfWidgets",
                 "PySide6.QtQuick3D", "PySide6.QtLocation", "PySide6.QtWebSockets", "PySide6.QtSvgWidgets",
                 "PySide6.QtAxContainer", "PySide6.QtConcurrent", "PySide6.QtDBus", "PySide6.QtNetworkAuth"]

a = Analysis(
    ["run_gui.py"],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=excludes,
    noarchive=False,
)
if not WINDOWS:
    # libgomp.so.1 (OpenMP) нужен движку нейросети llama.cpp, а в минимальных системах его нет — кладём копию
    import glob as _glob
    gomp = sorted(_glob.glob("/usr/lib/x86_64-linux-gnu/libgomp.so.1*") + _glob.glob("/usr/lib/libgomp.so.1*"))
    if gomp:
        a.binaries.append(("llama-libs/libgomp.so.1", gomp[0], "BINARY"))
    else:
        print("ВНИМАНИЕ: libgomp.so.1 не найден — движку нейросети он понадобится из системы")

if not WINDOWS:
    # PySide6 тянет весь Qt (3D, графики, QML, мультимедиа — ~450 МБ), а окну нужны виджеты и WebEngine.
    # Оставляем библиотеки Qt, которые реально подключают нужные модули и плагины (по ldd), без QML и без
    # переводов Qt на чужие языки
    import os
    import re
    import subprocess

    def _dest(item):
        return item[0].replace("\\", "/")

    def _needs(path):
        try:
            out = subprocess.run(["ldd", path], capture_output=True, text=True, timeout=120).stdout
        except Exception:
            return set()
        return set(re.findall(r"(libQt6[\w]+\.so\.6)", out))

    # корни: модули PySide6, которые попали в сборку (их импортирует pywebview), плагины Qt и процесс WebEngine
    wanted_mods = r"PySide6/Qt\w+\.abi3\.so$"
    dropped_plugins = ("/plugins/position/", "/plugins/egldeviceintegrations/", "/plugins/qmltooling/")
    by_name = {os.path.basename(_dest(b)): b for b in a.binaries}
    todo = [b[1] for b in a.binaries
            if re.search(wanted_mods, _dest(b)) or "libexec/QtWebEngineProcess" in _dest(b)
            or ("PySide6/Qt/plugins/" in _dest(b) and not any(p in _dest(b) for p in dropped_plugins))
            or os.path.basename(_dest(b)) == "libQt6WebEngineCore.so.6"]
    keep_qt = set()
    while todo:
        for name in _needs(todo.pop()):
            if name not in keep_qt and name in by_name:
                keep_qt.add(name)
                todo.append(by_name[name][1])

    def _keep_binary(b):
        d = _dest(b)
        if "PySide6/Qt/qml/" in d or any(p in d for p in dropped_plugins):
            return False
        name = os.path.basename(d)
        return not name.startswith("libQt6") or name in keep_qt

    def _keep_data(t):
        d = _dest(t)
        if "PySide6/Qt/qml/" in d:
            return False
        if "PySide6/Qt/translations/" in d:
            return bool(re.search(r"(qtwebengine_locales/(ru|en-US)\.pak|_ru\.qm)$", d))
        return True

    before = len(a.binaries)
    a.binaries = [b for b in a.binaries if _keep_binary(b)]
    a.datas = [t for t in a.datas if _keep_data(t)]
    print(f"Qt: оставлено библиотек Qt {len(keep_qt)}, убрано файлов {before - len(a.binaries)}")

pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Russificator",
    icon="russificator/resources/icon.ico" if WINDOWS else None,
    console=False,
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="Russificator")
