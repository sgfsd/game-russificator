"""Загрузка больших файлов при плохой сети: обрывы, зависания, мёртвые и «чужие» зеркала, докачка."""

from __future__ import annotations

import hashlib
import os
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from russificator import net

SIZE = 40 << 20
DATA = os.urandom(1 << 20) * 40          # 40 МБ: несколько кусков по 8 МБ
SHA = hashlib.sha256(DATA).hexdigest()


class Server:
    """Локальный сервер с поломками: ``mode`` по пути — ok | flaky | stall | 404 | other | norange."""

    def __init__(self):
        self.requests = []
        self.flaky_every = 3                    # каждый N-й ответ обрывается на полпути
        self.stall_once = True
        owner = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def do_GET(self):
                mode = self.path.strip("/").split("/")[0]
                owner.requests.append((mode, self.headers.get("Range")))
                if mode == "404":
                    self.send_response(404)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                if mode == "html":                          # прокси вместо файла отдал страницу с кодом 200
                    page = b"<html><body>Access denied</body></html>"
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(page)))
                    self.end_headers()
                    self.wfile.write(page)
                    return
                # The alternate mirror must be different even if the random last byte was "x".
                data = DATA if mode != "other" else DATA[:-1] + bytes([DATA[-1] ^ 1])
                m = re.match(r"bytes=(\d+)-(\d*)", self.headers.get("Range") or "")
                if mode == "norange" or not m:
                    start, end, code = 0, len(data) - 1, 200
                else:
                    start = int(m.group(1))
                    end = int(m.group(2)) if m.group(2) else len(data) - 1
                    code = 206
                if mode.startswith("range-") and self.headers.get("Range") != "bytes=0-0":
                    if self.headers.get("Range"):
                        if mode == "range-ignore":
                            start, end, code = 0, len(data) - 1, 200
                    elif mode == "range-damaged":
                        data = b"!" * len(data)
                    elif mode == "range-unavailable":
                        self.send_error(503)
                        return
                body = data[start:end + 1]
                self.send_response(code)
                self.send_header("Content-Length", str(len(body)))
                if code == 206:
                    self.send_header("Content-Range", f"bytes {start}-{end}/{len(data)}")
                # The stall is in the body. Do not hash 40 MiB concurrently on each
                # request before headers, racing the simulated 0.8-second timeout.
                digest = SHA if data is DATA else hashlib.sha256(data).hexdigest()
                self.send_header("X-Linked-ETag", f'"{digest}"')
                self.end_headers()
                n = len(owner.requests)
                try:
                    if mode.startswith("range-") and code == 206 and len(body) > 1:
                        if mode in ("range-damaged", "range-unavailable"):
                            self.wfile.write(body[:1 << 20])
                        time.sleep(2)
                        return
                    if mode == "flaky" and len(body) > 1 << 20 and n % owner.flaky_every == 0:
                        self.wfile.write(body[: len(body) // 2])
                        self.connection.close()             # обрыв посреди передачи
                        return
                    if mode == "stall" and len(body) > 1 << 20 and owner.stall_once:
                        owner.stall_once = False
                        self.wfile.write(body[: 1 << 20])
                        time.sleep(3)                       # «зависание» дольше тайм-аута чтения
                        return
                    if mode == "crawl":                     # 64 КБ/с — «провайдер душит» этот сервер
                        for i in range(0, len(body), 16 << 10):
                            self.wfile.write(body[i:i + (16 << 10)])
                            time.sleep(0.25)
                        return
                    if mode == "hang" and self.headers.get("Range") != "bytes=0-0":
                        self.wfile.write(body[: 2 << 20])
                        time.sleep(30)                      # дальше — ни байта
                        return
                    if mode == "slow":                      # ~10 МБ/с — успеваем отменить посреди
                        for i in range(0, len(body), 256 << 10):
                            self.wfile.write(body[i:i + (256 << 10)])
                            time.sleep(0.025)
                        return
                    self.wfile.write(body)
                except OSError:
                    pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.httpd.daemon_threads = True
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def url(self, mode: str) -> str:
        return f"{self.base}/{mode}/model.gguf"


@pytest.fixture
def srv(monkeypatch, tmp_path):
    monkeypatch.setattr(net, "READ_TIMEOUT", 1.5)
    monkeypatch.setattr(net, "_LOG_READY", True)          # журнал — в лог pytest, не в папку программы
    monkeypatch.setattr(net, "STALL_LIMIT", 20)
    s = Server()
    yield s
    s.httpd.shutdown()


def _check(path):
    assert path.is_file() and path.stat().st_size == SIZE
    assert hashlib.sha256(path.read_bytes()).hexdigest() == SHA
    assert not path.with_name(path.name + ".part").exists()
    assert not path.with_name(path.name + ".part.json").exists()


def test_flaky_and_stalling_connections_still_finish(srv, tmp_path):
    """Обрывы на полпути и зависшее соединение — загрузка доходит до конца целым файлом, в несколько
    соединений, и никто не сдаётся после пяти неудач."""
    srv.flaky_every = 2
    notes = []
    out = net.download([srv.url("flaky")], tmp_path / "m.gguf")
    _check(out)
    out2 = net.download([srv.url("stall")], tmp_path / "s.gguf", notes=notes.append)
    _check(out2)
    ranges = {r for m, r in srv.requests if m == "flaky"}
    assert len(ranges) > 4                                   # куски, а не один поток
    assert any("127.0.0.1" in n and "замолчал" in n for n in notes)   # окну сказали, что случилось


def test_dead_and_foreign_mirrors_are_skipped(srv, tmp_path):
    """Первое зеркало без файла (404), второе с другой версией файла — берётся третье; файл верный."""
    notes = []
    out = net.download([srv.url("404"), srv.url("ok"), srv.url("other")], tmp_path / "m.gguf", notes=notes.append)
    _check(out)
    assert not [r for m, r in srv.requests if m == "other" and r != "bytes=0-0"]   # «чужое» не качали
    out = net.download([srv.url("norange")], tmp_path / "n.gguf")                 # без кусков — одним потоком
    _check(out)


def test_resume_after_cancel_continues_from_saved_pieces(srv, tmp_path):
    """Отмена посреди загрузки сохраняет куски; следующий вызов докачивает только недостающее."""
    cancel = threading.Event()
    dest = tmp_path / "m.gguf"
    seen = []

    def progress(done, total):
        seen.append(done)
        if done > SIZE // 3:
            cancel.set()

    with pytest.raises(net.Cancelled):
        net.download([srv.url("slow")], dest, progress=progress, cancel=cancel)
    assert dest.with_name("m.gguf.part.json").is_file()
    first = len(srv.requests)
    got = []
    net.download([srv.url("slow")], dest, progress=lambda d, t: got.append(d))
    _check(dest)
    assert SIZE // 4 < got[0] < SIZE                          # продолжили, а не начали заново
    starts = [int(re.match(r"bytes=(\d+)", r).group(1)) for m, r in srv.requests[first:] if r and r != "bytes=0-0"]
    assert starts and min(starts) > 0                        # с начала файла заново не качали


def test_wrong_checksum_is_reported_and_removed(srv, tmp_path, monkeypatch):
    """Сервер сообщил одну сумму, а пришёл другой файл — файл удаляется, ошибка понятная."""
    monkeypatch.setattr(net, "_sha", lambda v: "0" * 64 if v else "")
    with pytest.raises(net.NetError, match="повреждённым"):
        net.download([srv.url("ok")], tmp_path / "m.gguf", sha256="1" * 64)
    assert not (tmp_path / "m.gguf.part").exists()


def test_all_mirrors_down_gives_clear_error(srv, tmp_path):
    with pytest.raises(net.NetError, match="HTTP 404"):
        net.download([srv.url("404"), srv.url("404")], tmp_path / "m.gguf")


def test_throttled_mirror_gives_way_to_fast_one(srv, tmp_path, monkeypatch):
    """Один сервер душат до 64 КБ/с, другой быстрый — медленные соединения переходят на быстрый,
    загрузка не тянется часами."""
    monkeypatch.setattr(net, "SLOW_AFTER", 2)
    started = time.monotonic()
    out = net.download([srv.url("crawl"), srv.url("ok")], tmp_path / "m.gguf")
    _check(out)
    assert time.monotonic() - started < 30
    crawled = [r for m, r in srv.requests if m == "crawl" and r != "bytes=0-0"]
    assert crawled                                            # медленный тоже пробовали


def test_everything_hangs_error_keeps_downloaded_part(srv, tmp_path, monkeypatch):
    """Все серверы замолчали — через STALL_LIMIT понятная ошибка, скачанное остаётся для докачки."""
    monkeypatch.setattr(net, "STALL_LIMIT", 4)
    dest = tmp_path / "m.gguf"
    with pytest.raises(net.NetError) as e:
        net.download([srv.url("hang")], dest)
    msg = str(e.value)
    assert "нет данных" in msg and "Скачать" in msg and "127.0.0.1" in msg
    assert dest.with_name("m.gguf.part").is_file() and dest.with_name("m.gguf.part.json").is_file()


def test_strict_download_ignores_what_the_server_says(srv, tmp_path):
    """Исполняемые архивы (BepInEx, XUnity, llama.cpp) и зеркала GitHub: файл принимается только с
    SHA-256, записанной в программе. Зеркало с другим файлом (и своим хешем в заголовке) не годится,
    хотя без strict его хеш был бы важнее записанного."""
    with pytest.raises(net.NetError):
        net.download([srv.url("other")], tmp_path / "x.zip", sha256=SHA, strict=True)
    assert not (tmp_path / "x.zip").exists()
    out = net.download([srv.url("other"), srv.url("ok")], tmp_path / "m.zip", sha256=SHA, strict=True)
    _check(out)
    with pytest.raises(ValueError):
        net.download([srv.url("ok")], tmp_path / "y.zip", strict=True)          # strict без хеша — ошибка


def test_strict_download_skips_a_mirror_that_answers_with_a_page(srv, tmp_path):
    """github.com не открывается, первое зеркало вместо архива отдаёт страницу с кодом 200: её размер не
    становится «правильным», нормальное зеркало не отбраковывается — файл скачивается с него."""
    out = net.download([srv.url("html"), srv.url("ok")], tmp_path / "a.zip", sha256=SHA, expected_size=SIZE,
                       strict=True)
    _check(out)
    out = net.download([srv.url("html"), srv.url("norange")], tmp_path / "b.zip", sha256=SHA, expected_size=SIZE,
                       strict=True)                                            # без кусков — одним потоком
    _check(out)


def test_github_mirrors_follow_the_original():
    urls = net.with_github_mirrors(["https://github.com/a/b/releases/download/v1/x.zip", "https://example.com/y"])
    assert urls[0] == "https://github.com/a/b/releases/download/v1/x.zip" and urls[1] == "https://example.com/y"
    assert all(u.endswith("github.com/a/b/releases/download/v1/x.zip") for u in urls[2:])
    assert len(urls) == 2 + len(net.GITHUB_PROXIES)


@pytest.mark.parametrize("mode", ["range-stall", "range-ignore"])
def test_pinned_archive_retries_whole_get_after_range_probe(srv, tmp_path, monkeypatch, mode):
    """#17: probe отвечает 206, но обычный Range висит или больше не поддерживается."""
    from russificator.engines.unity import xunity
    monkeypatch.setattr(net, "READ_TIMEOUT", 0.8)
    monkeypatch.setattr(net, "STALL_LIMIT", 1)
    monkeypatch.setattr(xunity.paths, "tools_dir", lambda: tmp_path)
    monkeypatch.setattr(xunity, "sources", lambda url: [url])
    monkeypatch.setitem(xunity.PINNED, "model.gguf", (SHA, SIZE))
    events = []
    dest = xunity._cached(srv.url(mode), lambda msg, frac: events.append(msg), None)
    _check(dest)
    assert (mode, "bytes=0-0") in srv.requests
    assert any(r and r != "bytes=0-0" for _, r in srv.requests)
    assert srv.requests.count((mode, None)) == 1
    assert any("без Range" in msg for msg in events)
    count = len(srv.requests)
    assert xunity._cached(srv.url(mode), lambda *_: None, None) == dest
    assert len(srv.requests) == count


@pytest.mark.parametrize("mode", ["range-damaged", "range-unavailable"])
def test_failed_plain_get_never_replaces_cache_or_discards_partial(srv, tmp_path, monkeypatch, mode):
    """Полученный кусок остаётся для докачки, HTML/подмена не становятся готовым архивом."""
    monkeypatch.setattr(net, "READ_TIMEOUT", 0.8)
    monkeypatch.setattr(net, "STALL_LIMIT", 1)
    dest = tmp_path / "prior.zip"
    dest.write_bytes(b"previous")
    before_fallback = []
    whole = net._whole_pinned

    def measure(*args, **kwargs):
        before_fallback.append(net.partial_bytes(dest))
        return whole(*args, **kwargs)

    monkeypatch.setattr(net, "_whole_pinned", measure)
    with pytest.raises(net.NetError, match="без Range"):
        net.download(srv.url(mode), dest, sha256=SHA, expected_size=SIZE, strict=True, retries=0)
    assert dest.read_bytes() == b"previous"
    assert (mode, None) in srv.requests
    assert 0 < net.partial_bytes(dest) < SIZE
    assert before_fallback == [net.partial_bytes(dest)]
    assert dest.with_name(dest.name + ".part.json").exists()
    _check(net.download(srv.url("ok"), dest, sha256=SHA, expected_size=SIZE, strict=True))


def test_cancelled_range_download_does_not_fall_back(srv, tmp_path, monkeypatch):
    cancel = threading.Event()
    monkeypatch.setattr(net, "READ_TIMEOUT", 0.8)
    with pytest.raises(net.Cancelled):
        net.download(srv.url("range-stall"), tmp_path / "test.zip", progress=lambda *_: cancel.set(),
                     cancel=cancel, sha256=SHA, expected_size=SIZE, strict=True)
    assert ("range-stall", None) not in srv.requests


def test_atomic_finish_preserves_previous_file_if_replace_fails(tmp_path, monkeypatch):
    dest, part = tmp_path / "archive", tmp_path / "archive.part"
    dest.write_bytes(b"previous")
    part.write_bytes(b"new")

    def denied(src, dst):
        raise PermissionError

    monkeypatch.setattr(net.os, "replace", denied)
    monkeypatch.setattr(net.time, "sleep", lambda _: None)
    with pytest.raises(PermissionError):
        net._finish(part, dest)
    assert dest.read_bytes() == b"previous" and part.read_bytes() == b"new"


@pytest.mark.parametrize("available", [False, True])
def test_pinned_retry_with_nonrange_probe_does_not_use_sparse_size(srv, tmp_path, monkeypatch, available):
    """After a failed ranged download, the next CDN may only support full requests."""
    import json
    dest = tmp_path / "bepinex.zip"
    dest.write_bytes(b"old-file")
    part = tmp_path / "bepinex.zip.part"
    state = tmp_path / "bepinex.zip.part.json"
    part.write_bytes(DATA[:1024])
    with part.open("r+b") as f:
        f.truncate(SIZE)
    state.write_text(json.dumps({"size": SIZE, "sha256": SHA, "segs": [[0, SIZE, 1024]]}))
    monkeypatch.setattr(net, "probe", lambda url: net.RemoteFile(url, SIZE, SHA, False))
    if available:
        _check(net.download(srv.url("norange"), dest, sha256=SHA, expected_size=SIZE, strict=True, retries=0))
    else:
        with pytest.raises(net.NetError):
            net.download(srv.url("404"), dest, sha256=SHA, expected_size=SIZE, strict=True, retries=0)
        assert dest.read_bytes() == b"old-file"
        assert state.exists() and net.partial_bytes(dest) == 1024
        assert part.stat().st_size == SIZE
    assert [header for _, header in srv.requests] == [None]
