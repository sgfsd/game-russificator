"""Привязка перевода к сцене: надпись отслеживается кадр за кадром, перевод «впаян» в неё.

В новелле надпись стоит на месте, а в игре с камерой (3D, платформер, вывеска на стене, табличка
над персонажем) движется весь кадр. Раньше это считалось «новой сценой»: перевод убирался и ждал
нового распознавания, то есть всё время мигал. Теперь у каждой надписи свой следящий (:class:`Anchor`):

  * точки на самих буквах (углы штрихов) ведутся от кадра к кадру пирамидальным методом
    Лукаса–Канаде (:func:`lk`) с проверкой «туда и обратно»: точка, которая не вернулась на место,
    отбрасывается;
  * по точкам считается преобразование из кадра, где надпись прочитана, в текущий
    (:func:`estimate`): перспектива (вывеска под углом, камера приблизилась или повернулась), а если
    точек для неё мало — аффинное. Надпись интерфейса, которая стоит на месте, пока под ней едет
    сцена, узнаётся отдельно и «прибита» к экрану без дрожи;
  * дрожь сглаживается фильтром One Euro (:class:`OneEuro`): медленные движения гладкие, быстрые без
    запаздывания. Положение к моменту показа предсказывается по скорости, поэтому перевод не
    отстаёт от камеры;
  * время от времени точки сверяются с исходным кадром, и ошибка не накапливается. Ушедшие
    за край и загороженные точки заменяются новыми;
  * надпись потеряна (сцена сменилась, точки «разбежались») — перевод скрывается сразу. Распознавание
    найдёт её снова, и тот же перевод вернётся на место без повторного перевода.

Перевод (заплатка :mod:`.inline`) рисуется один раз, на кадре, где надпись прочитана. Дальше на
каждом кадре он переносится на место надписи (:func:`place`): с перспективой, со свежим фоном из
текущего кадра (стёртые буквы закрашиваются тем, что сейчас вокруг них), с цветом букв, как у
оригинала при нынешнем освещении, и с «дырами» там, где надпись чем-то загорожена. Персонаж,
прошедший перед вывеской, остаётся поверх перевода.

Файлы и память игры не трогаются: всё строится по снимку экрана и рисуется в отдельном окне поверх
игры. Выключили перевод — игра такая же, как была.
"""

from __future__ import annotations

import math
from typing import List, Optional, Tuple

import numpy as np

Rect = Tuple[int, int, int, int]

#: кадр для слежения уменьшается до такой ширины (целым множителем): точности хватает, а быстрее в разы
TRACK_WIDTH = 960
#: уровней пирамиды: за кадр надпись может сдвинуться на ~2^LEVELS·WIN пикселей кадра слежения
LEVELS = 5
#: полуразмер окна вокруг точки (окно 2·WIN+1)
WIN = 5
MAX_POINTS = 36
MIN_POINTS = 5
#: точка «вернулась на место» при проверке туда-обратно, пикселей кадра слежения
FB_MAX = 0.9
#: точка совпадает с моделью движения
RANSAC_TOL = 1.4
RANSAC_ITERS = 64
#: надпись стоит на месте (интерфейс поверх движущейся сцены): точки не дальше стольких пикселей
STATIC_TOL = 0.45
#: сходство надписи с исходной (нормированная корреляция), ниже которого она «другая» или загорожена
NCC_CHANGED = 0.6
NCC_GONE = 0.3
#: точки сверяются с исходным кадром не чаще
REFINE_EVERY = 0.35
#: надпись двигалась столько секунд назад — она «в движении» (скрывается сразу, если потеряна)
MOVING_HOLD = 0.6
#: на сколько вперёд предсказывать положение к показу, не больше, с
MAX_PREDICT = 0.08
#: надпись стоит на месте, если на месте столько её «чернильных» точек (пиксели самих букв)
INK_STILL = 0.8


# ================================================================== кадр для слежения

class Gray:
    """Кадр для слежения: яркость, уменьшенная целым множителем до :data:`TRACK_WIDTH`, и её пирамида
    (уровни и производные считаются по требованию)."""

    __slots__ = ("f", "at", "_lv")

    def __init__(self, img, at: float = 0.0, width: int = TRACK_WIDTH) -> None:
        h, w = img.shape[:2]
        f = max(1, -(-w // max(1, width)))
        self.f, self.at = f, at
        hh, ww = h // f, w // f
        if f == 1:
            base = img[..., 0].astype(np.float32)
            base += img[..., 1]
            base += img[..., 1]
            base += img[..., 2]
            base *= 0.25
        else:
            # яркость блока f×f по четырём его пикселям (зелёный дважды, красный и синий по разу,
            # из разных углов блока) — втрое быстрее честного среднего, а для слежения не хуже
            e = f - 1
            acc = img[0:hh * f:f, 0:ww * f:f, 1].astype(np.uint16)
            acc += img[e:hh * f:f, e:ww * f:f, 1]
            acc += img[0:hh * f:f, e:ww * f:f, 2]
            acc += img[e:hh * f:f, 0:ww * f:f, 0]
            base = acc.astype(np.float32)
            base *= 0.25
        self._lv: List[np.ndarray] = [base]

    @property
    def shape(self) -> Tuple[int, int]:
        return self._lv[0].shape

    def level(self, n: int) -> np.ndarray:
        while len(self._lv) <= n:
            prev = self._lv[-1]
            h2, w2 = prev.shape[0] // 2, prev.shape[1] // 2
            if h2 < 8 or w2 < 8:
                return prev
            nxt = prev[0:2 * h2:2, 0:2 * w2:2] + prev[1:2 * h2:2, 0:2 * w2:2]
            nxt += prev[0:2 * h2:2, 1:2 * w2:2]
            nxt += prev[1:2 * h2:2, 1:2 * w2:2]
            nxt *= 0.25
            self._lv.append(nxt)
        return self._lv[n]

    def levels(self, want: int) -> int:
        """Сколько уровней есть (не больше ``want``)."""
        for n in range(1, want):
            if self.level(n) is self._lv[n - 1]:
                return n
        return want

    def light(self) -> None:
        """Оставить только сам кадр (пирамида пересчитается, если понадобится) — для запаса кадров."""
        del self._lv[1:]

    # перевод координат: кадр игры ↔ кадр слежения
    def to_track(self, pts) -> np.ndarray:
        p = np.asarray(pts, np.float64)
        return (p - (self.f - 1) / 2.0) / self.f

    def matrix(self) -> np.ndarray:
        """Из координат кадра слежения в координаты кадра игры."""
        f = float(self.f)
        return np.array([[f, 0, (f - 1) / 2.0], [0, f, (f - 1) / 2.0], [0, 0, 1.0]])


def sample(img: np.ndarray, x, y) -> np.ndarray:
    """Билинейная выборка картинки в дробных точках (за краем — краевые пиксели)."""
    h, w = img.shape
    x = np.clip(x, 0.0, w - 1.001)
    y = np.clip(y, 0.0, h - 1.001)
    x0 = x.astype(np.intp)
    y0 = y.astype(np.intp)
    fx = (x - x0).astype(np.float32)
    fy = (y - y0).astype(np.float32)
    flat = img.ravel()
    i = y0 * w + x0
    a = flat[i]
    b = flat[i + 1]
    c = flat[i + w]
    d = flat[i + w + 1]
    return a + (b - a) * fx + (c - a) * fy + (a - b - c + d) * (fx * fy)


def _box(a: np.ndarray, r: int) -> np.ndarray:
    """Сумма по квадрату (2r+1)² через накопленные суммы (края — повтор крайних пикселей)."""
    p = np.pad(a, ((r + 1, r), (r + 1, r)), mode="edge")
    p[0, :] = 0
    p[:, 0] = 0
    c = p.cumsum(0).cumsum(1)
    k = 2 * r + 1
    return c[k:, k:] - c[:-k, k:] - c[k:, :-k] + c[:-k, :-k]


def _ink_points(g: Gray, box: Tuple[float, float, float, float], n: int = 240):
    """Пиксели самих букв в рамке надписи (кадр слежения): самые светлые и самые тёмные, заметно
    отличающиеся от середины рамки. (координаты x, y), яркости — или (None, None)."""
    im = g.level(0)
    H, W = im.shape
    x0, y0 = max(0, int(math.floor(box[0]))), max(0, int(math.floor(box[1])))
    x1, y1 = min(W, int(math.ceil(box[2]))), min(H, int(math.ceil(box[3])))
    if x1 - x0 < 3 or y1 - y0 < 3:
        return None, None
    sub = im[y0:y1, x0:x1]
    mid = float(np.median(sub))
    dev = np.abs(sub - mid)
    lim = max(30.0, float(np.percentile(dev, 80)))
    ys, xs = np.nonzero(dev >= lim)
    if len(ys) < 12:
        return None, None
    pick = np.linspace(0, len(ys) - 1, min(n, len(ys))).astype(np.intp)
    xs, ys = xs[pick] + x0, ys[pick] + y0
    return (xs, ys), im[ys, xs].copy()


def corners(g: Gray, box: Tuple[float, float, float, float], n: int = MAX_POINTS,
            border: int = WIN + 1) -> np.ndarray:
    """Углы (Ши–Томаси) в прямоугольнике кадра слежения: сильные и равномерно по всей надписи."""
    im = g.level(0)
    H, W = im.shape
    x0, y0 = max(border, int(math.floor(box[0]))), max(border, int(math.floor(box[1])))
    x1, y1 = min(W - border, int(math.ceil(box[2]))), min(H - border, int(math.ceil(box[3])))
    if x1 - x0 < 3 or y1 - y0 < 3:
        return np.zeros((0, 2), np.float32)
    sub = im[y0 - 1:y1 + 1, x0 - 1:x1 + 1]
    sx = (sub[1:-1, 2:] - sub[1:-1, :-2]) * 0.5
    sy = (sub[2:, 1:-1] - sub[:-2, 1:-1]) * 0.5
    sxx, syy, sxy = _box(sx * sx, 1), _box(sy * sy, 1), _box(sx * sy, 1)
    lam = 0.5 * (sxx + syy - np.sqrt(np.maximum((sxx - syy) ** 2 + 4 * sxy * sxy, 0)))
    top = float(lam.max())
    if top <= 9 * 4.0:
        return np.zeros((0, 2), np.float32)
    hh, ww = lam.shape
    cell = max(2, int(math.sqrt(hh * ww / (2.5 * n))))
    gh, gw = -(-hh // cell), -(-ww // cell)
    pad = np.full((gh * cell, gw * cell), -1.0, np.float32)
    pad[:hh, :ww] = lam
    blocks = pad.reshape(gh, cell, gw, cell).transpose(0, 2, 1, 3).reshape(gh, gw, cell * cell)
    arg = blocks.argmax(2)
    val = np.take_along_axis(blocks, arg[..., None], 2)[..., 0]
    keep = val > max(0.04 * top, 9 * 4.0)
    if not keep.any():
        return np.zeros((0, 2), np.float32)
    ry, rx = np.nonzero(keep)
    a = arg[ry, rx]
    py = ry * cell + a // cell
    px = rx * cell + a % cell
    order = np.argsort(-val[ry, rx])[:n]
    return np.stack([px[order] + x0, py[order] + y0], 1).astype(np.float32)


# ================================================================== точки: Лукас–Канаде

_OFFS: dict = {}


def _offsets(win: int):
    o = _OFFS.get(win)
    if o is None:
        ys, xs = np.mgrid[-win:win + 1, -win:win + 1]
        o = _OFFS[win] = (xs.ravel().astype(np.float32)[None], ys.ravel().astype(np.float32)[None])
    return o


def _window(img: np.ndarray, px, py, win: int):
    """Окна вокруг точек и производные яркости в них (по окну на пиксель шире — без расчёта по
    всему кадру): (яркость за вычетом средней, d/dx, d/dy), каждое (точек, (2·win+1)²)."""
    ox, oy = _offsets(win + 1)
    k = 2 * win + 3
    g = sample(img, px + ox, py + oy).reshape(-1, k, k)
    inner = g[:, 1:-1, 1:-1].reshape(len(g), -1)
    gx = ((g[:, 1:-1, 2:] - g[:, 1:-1, :-2]) * 0.5).reshape(len(g), -1)
    gy = ((g[:, 2:, 1:-1] - g[:, :-2, 1:-1]) * 0.5).reshape(len(g), -1)
    return inner - inner.mean(1, keepdims=True), gx, gy


def lk(prev: Gray, cur: Gray, pts, guess=None, win: int = WIN, iters: int = 8,
       levels: int = LEVELS, shape=None) -> Tuple[np.ndarray, np.ndarray]:
    """Где точки ``pts`` кадра ``prev`` оказались на кадре ``cur``: (новые точки, удалось ли).

    Окна сравниваются за вычетом своей средней яркости — плавная смена освещения не мешает.
    ``shape`` — известное искажение окрестности каждой точки (матрицы 2×2: масштаб, поворот,
    наклон): окно на ``cur`` берётся искажённым, и точки находятся, даже если надпись с тех пор
    сильно увеличилась, уменьшилась или повернулась."""
    pts = np.asarray(pts, np.float32).reshape(-1, 2)
    n = len(pts)
    if n == 0:
        return pts.copy(), np.zeros(0, bool)
    ox, oy = _offsets(win)
    top = min(prev.levels(levels), cur.levels(levels)) - 1
    d = np.zeros((n, 2), np.float32) if guess is None else \
        (np.asarray(guess, np.float32).reshape(-1, 2) - pts)
    d /= float(2 ** top)
    ok = np.ones(n, bool)
    res = np.zeros(n, np.float32)
    contrast = np.ones(n, np.float32)
    if shape is not None:
        A = np.asarray(shape, np.float64).reshape(n, 2, 2)
        ait = np.linalg.inv(A).transpose(0, 2, 1).astype(np.float32)
        A = A.astype(np.float32)
        wx = A[:, 0, 0:1] * ox + A[:, 0, 1:2] * oy          # смещения окна на cur
        wy = A[:, 1, 0:1] * ox + A[:, 1, 1:2] * oy
    for lev in range(top, -1, -1):
        s = float(2 ** lev)
        px, py = pts[:, :1] / s, pts[:, 1:] / s
        J = cur.level(lev)
        Iw, Gx, Gy = _window(prev.level(lev), px, py, win)
        if shape is None:
            X, Y = px + ox, py + oy
        else:
            X, Y = px + wx, py + wy
            Gx, Gy = ait[:, 0, 0:1] * Gx + ait[:, 0, 1:2] * Gy, ait[:, 1, 0:1] * Gx + ait[:, 1, 1:2] * Gy
        sxx, syy, sxy = (Gx * Gx).sum(1), (Gy * Gy).sum(1), (Gx * Gy).sum(1)
        det = sxx * syy - sxy * sxy
        mineig = 0.5 * (sxx + syy - np.sqrt(np.maximum((sxx - syy) ** 2 + 4 * sxy * sxy, 0)))
        textured = mineig > 1.5 * X.shape[1]
        det = np.where(textured, det, 1.0)
        for _ in range(iters if lev == 0 else max(3, iters // 2)):
            Jw = sample(J, X + d[:, :1], Y + d[:, 1:])
            Jw -= Jw.mean(1, keepdims=True)
            e = Iw - Jw
            bx, by = (e * Gx).sum(1), (e * Gy).sum(1)
            dx = np.where(textured, (syy * bx - sxy * by) / det, 0.0)
            dy = np.where(textured, (sxx * by - sxy * bx) / det, 0.0)
            np.clip(dx, -win, win, out=dx)
            np.clip(dy, -win, win, out=dy)
            d[:, 0] += dx
            d[:, 1] += dy
            if float(np.abs(dx).mean()) < 0.02 and float(np.abs(dy).mean()) < 0.02:
                break
        if lev == 0:
            ok &= textured
            Jw = sample(J, X + d[:, :1], Y + d[:, 1:])
            Jw -= Jw.mean(1, keepdims=True)
            res = np.abs(Iw - Jw).mean(1)
            contrast = np.abs(Iw).mean(1)
        else:
            d *= 2.0
    new = pts + d
    h, w = prev.shape
    ok &= np.isfinite(new).all(1)
    ok &= (new[:, 0] >= 0) & (new[:, 0] <= w - 1) & (new[:, 1] >= 0) & (new[:, 1] <= h - 1)
    ok &= res <= 0.45 * contrast + 2.0
    return new, ok


def unchanged(prev: Gray, cur: Gray, pts, win: int = WIN, tol: float = 2.0) -> np.ndarray:
    """Окна вокруг точек на двух кадрах одинаковы (надпись и всё вокруг неё не сдвинулись)."""
    pts = np.asarray(pts, np.float32).reshape(-1, 2)
    if not len(pts):
        return np.zeros(0, bool)
    ox, oy = _offsets(win)
    X, Y = pts[:, :1] + ox, pts[:, 1:] + oy
    a, b = sample(prev.level(0), X, Y), sample(cur.level(0), X, Y)
    return np.abs(a - b).mean(1) < tol


# ================================================================== модели движения

def jacobian(H: np.ndarray, pts) -> np.ndarray:
    """Местное искажение преобразования в точках: матрицы 2×2 (как меняется окрестность точки)."""
    p = np.asarray(pts, np.float64).reshape(-1, 2)
    ex, ey = np.array([0.5, 0.0]), np.array([0.0, 0.5])
    dx = project(H, p + ex) - project(H, p - ex)
    dy = project(H, p + ey) - project(H, p - ey)
    return np.stack([dx, dy], 2)


def project(H: np.ndarray, pts) -> np.ndarray:
    p = np.asarray(pts, np.float64).reshape(-1, 2)
    q = p @ H[:2, :2].T + H[:2, 2]
    w = p @ H[2, :2] + H[2, 2]
    w = np.where(np.abs(w) < 1e-9, 1e-9, w)
    return q / w[:, None]


def _norm_t(p: np.ndarray) -> np.ndarray:
    c = p.mean(0)
    s = math.sqrt(2) / max(1e-9, float(np.sqrt(((p - c) ** 2).sum(1)).mean()))
    return np.array([[s, 0, -s * c[0]], [0, s, -s * c[1]], [0, 0, 1.0]])


def fit_homography(src, dst) -> Optional[np.ndarray]:
    """Перспектива по точкам (нормированный DLT, наименьшие квадраты); нужно не меньше 4 точек."""
    src, dst = np.asarray(src, np.float64), np.asarray(dst, np.float64)
    if len(src) < 4:
        return None
    ts, td = _norm_t(src), _norm_t(dst)
    a = src @ ts[:2, :2].T + ts[:2, 2]
    b = dst @ td[:2, :2].T + td[:2, 2]
    n = len(a)
    A = np.zeros((2 * n, 9))
    A[0::2, 0:2], A[0::2, 2] = a, 1
    A[0::2, 6:8] = -b[:, :1] * a
    A[0::2, 8] = -b[:, 0]
    A[1::2, 3:5], A[1::2, 5] = a, 1
    A[1::2, 6:8] = -b[:, 1:] * a
    A[1::2, 8] = -b[:, 1]
    try:
        _, _, vt = np.linalg.svd(A)
        H = np.linalg.inv(td) @ vt[-1].reshape(3, 3) @ ts
    except np.linalg.LinAlgError:
        return None
    if abs(H[2, 2]) < 1e-12 or not np.isfinite(H).all():
        return None
    return H / H[2, 2]


def fit_affine(src, dst) -> Optional[np.ndarray]:
    src, dst = np.asarray(src, np.float64), np.asarray(dst, np.float64)
    if len(src) < 3:
        return None
    A = np.concatenate([src, np.ones((len(src), 1))], 1)
    try:
        M, *_ = np.linalg.lstsq(A, dst, rcond=None)
    except np.linalg.LinAlgError:
        return None
    H = np.eye(3)
    H[:2, :] = M.T
    return H if np.isfinite(H).all() else None


def fit_shift(src, dst) -> np.ndarray:
    H = np.eye(3)
    H[:2, 2] = np.median(np.asarray(dst, np.float64) - np.asarray(src, np.float64), 0)
    return H


def homography4(src, dst) -> Optional[np.ndarray]:
    """Перспектива ровно по четырём парам точек."""
    src, dst = np.asarray(src, np.float64), np.asarray(dst, np.float64)
    A = np.zeros((8, 8))
    b = np.zeros(8)
    for i in range(4):
        x, y = src[i]
        u, v = dst[i]
        A[2 * i] = [x, y, 1, 0, 0, 0, -u * x, -u * y]
        A[2 * i + 1] = [0, 0, 0, x, y, 1, -v * x, -v * y]
        b[2 * i], b[2 * i + 1] = u, v
    try:
        h = np.linalg.solve(A, b)
    except np.linalg.LinAlgError:
        return None
    return np.append(h, 1.0).reshape(3, 3)


def _ransac_affine(src: np.ndarray, dst: np.ndarray, tol: float, iters: int,
                   rng: np.random.Generator) -> np.ndarray:
    """Какие пары точек согласны с одним аффинным движением (RANSAC по тройкам точек)."""
    n = len(src)
    idx = rng.integers(0, n, (iters, 3))
    P = np.concatenate([src[idx], np.ones((iters, 3, 1))], 2)
    det = np.linalg.det(P)
    spread = max(1.0, float(np.ptp(src, 0).max()))
    good = np.abs(det) > 1e-3 * spread
    if not good.any():
        return np.zeros(n, bool)
    M = np.linalg.solve(P[good], dst[idx[good]])                    # (k, 3, 2)
    A = np.concatenate([src, np.ones((n, 1))], 1)
    pred = np.einsum("nj,kjc->knc", A, M)
    err = np.sqrt(((pred - dst[None]) ** 2).sum(2))
    inl = err < tol
    return inl[int(inl.sum(1).argmax())]


def _residual(H: np.ndarray, src, dst) -> float:
    return float(np.median(np.sqrt(((project(H, src) - dst) ** 2).sum(1))))


def sane(H: Optional[np.ndarray], box: Tuple[float, float, float, float]) -> bool:
    """Преобразование правдоподобно: рамка надписи остаётся выпуклой, не переворачивается и не
    сжимается/растягивается больше чем в 5 раз."""
    if H is None or not np.isfinite(H).all():
        return False
    x0, y0, x1, y1 = box
    q = project(H, [(x0, y0), (x1, y0), (x1, y1), (x0, y1)])
    cross = []
    for i in range(4):
        a, b, c = q[i], q[(i + 1) % 4], q[(i + 2) % 4]
        cross.append((b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0]))
    if not all(c > 0 for c in cross):
        return False                                             # вывернута или отражена
    area0 = max(1e-6, (x1 - x0) * (y1 - y0))
    area = 0.5 * abs(sum(q[i][0] * q[(i + 1) % 4][1] - q[(i + 1) % 4][0] * q[i][1] for i in range(4)))
    return 0.2 <= area / area0 <= 5.0


def estimate(src, dst, box, rng: Optional[np.random.Generator] = None
             ) -> Tuple[Optional[np.ndarray], np.ndarray, str]:
    """Движение надписи по парам точек (исходный кадр → текущий): (матрица 3×3, какие точки
    согласны, вид). Вид: ``static`` — стоит на месте, ``shift``, ``affine``, ``persp``."""
    src, dst = np.asarray(src, np.float64), np.asarray(dst, np.float64)
    n = len(src)
    none = np.zeros(n, bool)
    if n < 2:
        return None, none, ""
    still = np.sqrt(((dst - src) ** 2).sum(1)) < STATIC_TOL
    if still.sum() >= max(2, 0.6 * n):
        return np.eye(3), still, "static"
    if n < MIN_POINTS:
        H = fit_shift(src, dst)
        inl = np.sqrt(((project(H, src) - dst) ** 2).sum(1)) < RANSAC_TOL
        return (H, inl, "shift") if inl.sum() >= 2 else (None, none, "")
    rng = rng or np.random.default_rng(0)
    inl = _ransac_affine(src, dst, RANSAC_TOL, RANSAC_ITERS, rng)
    # надпись движется целиком: так двигаются почти все её точки (загороженные и ушедшие за край
    # отсеяны раньше). Если одним движением объясняется только часть — это не движение, а
    # искажение самой надписи (глитч, волна, смена текста): следить не за чем
    if inl.sum() < max(MIN_POINTS - 1, 0.7 * n):
        return None, none, ""
    A = fit_affine(src[inl], dst[inl])
    if A is None:
        return None, none, ""
    kind, H = "affine", A
    # перспектива — если точек хватает и они по всей надписи, а модель заметно точнее аффинной
    sp = np.ptp(src[inl], 0)
    if inl.sum() >= 8 and sp.min() >= 4:
        P = fit_homography(src[inl], dst[inl])
        if P is not None and sane(P, box):
            ra, rp = _residual(A, src[inl], dst[inl]), _residual(P, src[inl], dst[inl])
            if rp < 0.75 * ra and ra > 0.25:
                kind, H = "persp", P
    if not sane(H, box):
        return None, none, ""
    err = np.sqrt(((project(H, src) - dst) ** 2).sum(1))
    return H, err < RANSAC_TOL * 1.5, kind


# ================================================================== сглаживание

class OneEuro:
    """Фильтр One Euro (Casiez и др., 2012) для углов надписи: на месте — гладко, в движении —
    без запаздывания. Скорость общая для всех углов, чтобы форма надписи не «плыла»."""

    def __init__(self, min_cutoff: float = 1.5, beta: float = 0.08, d_cutoff: float = 2.0) -> None:
        self.min_cutoff, self.beta, self.d_cutoff = min_cutoff, beta, d_cutoff
        self.x: Optional[np.ndarray] = None
        self.dx: Optional[np.ndarray] = None
        self.t = 0.0

    @staticmethod
    def _alpha(dt: float, cutoff: float) -> float:
        tau = 1.0 / (2 * math.pi * cutoff)
        return 1.0 / (1.0 + tau / dt)

    def reset(self, x: np.ndarray, t: float) -> np.ndarray:
        self.x = np.array(x, np.float64)
        self.dx = np.zeros_like(self.x)
        self.t = t
        return self.x

    def __call__(self, x: np.ndarray, t: float) -> np.ndarray:
        if self.x is None:
            return self.reset(x, t)
        dt = max(1e-3, t - self.t)
        raw_dx = (x - self.x) / dt
        ad = self._alpha(dt, self.d_cutoff)
        self.dx = ad * raw_dx + (1 - ad) * self.dx
        speed = float(np.abs(self.dx).max())
        a = self._alpha(dt, self.min_cutoff + self.beta * speed)
        self.x = a * x + (1 - a) * self.x
        self.t = t
        return self.x


# ================================================================== следящий за надписью

class Anchor:
    """Следящий за одной надписью: где она сейчас относительно кадра, на котором прочитана.

    Координаты снаружи — кадра игры; внутри — кадра слежения (:class:`Gray`)."""

    def __init__(self, gray: Gray, rect: Rect, line_h: float, at: float) -> None:
        self.ref = gray
        self.last = gray
        self.rect = rect
        x, y, w, h = rect
        t0 = gray.to_track([(x, y), (x + w, y + h)])
        pad = max(1.0, 0.15 * line_h / gray.f)
        self.box = (float(t0[0, 0]), float(t0[0, 1]), float(t0[1, 0]), float(t0[1, 1]))
        pts = corners(gray, (t0[0, 0] - pad, t0[0, 1] - pad, t0[1, 0] + pad, t0[1, 1] + pad))
        self.ok = len(pts) >= MIN_POINTS
        self.ref_pts = pts.astype(np.float64)
        self.pts = pts.astype(np.float64)
        self.alive = np.ones(len(pts), bool)
        self.n0 = len(pts)
        self.step: Optional[np.ndarray] = None      # сдвиг точек за прошлый кадр (прогноз)
        self.step_dt = 1.0
        self.H = np.eye(3)                     # исходный кадр слежения → текущий
        self.kind = "static"
        self.lost = False
        self.lost_at: Optional[float] = None
        self.moving_at = -1e9                  # когда надпись в последний раз была не на исходном месте
        self.content_at = at                   # когда надпись в последний раз была «не такой» (NCC)
        self.refined_at = at
        self.at = at
        self.ncc = 1.0
        self.updates = 0
        self.full_rect = np.array([(x, y), (x + w, y), (x + w, y + h), (x, y + h)], np.float64)
        self.filter = OneEuro()
        self.shown = self.full_rect.copy()     # углы надписи на экране (сглаженные)
        self.vel = np.zeros_like(self.shown)
        self._rng = np.random.default_rng(len(pts) * 7919 + int(x) * 31 + int(y))
        # образец для сверки «та же ли это надпись»: сетка точек по рамке надписи
        gx = np.linspace(self.box[0], self.box[2], 24)
        gy = np.linspace(self.box[1], self.box[3], 6)
        self.grid = np.stack(np.meshgrid(gx, gy), -1).reshape(-1, 2)
        tpl = sample(gray.level(0), self.grid[:, 0], self.grid[:, 1]).astype(np.float64)
        tpl -= tpl.mean()
        self.tpl_norm = float(np.sqrt((tpl ** 2).sum()))
        self.tpl = tpl / max(1e-6, self.tpl_norm)
        self.ink_xy, self.ink_val = _ink_points(gray, self.box)
        self.ink_still = True                    # буквы на исходном месте (последняя проверка)

    def _ink_here(self, gray: Gray) -> bool:
        """Буквы на исходном месте: почти все пиксели букв той же яркости. Фон между буквами и
        вокруг не в счёт — подсказка интерфейса поверх едущей сцены «стоит»."""
        if self.ink_xy is None:
            return False
        cur = gray.level(0)[self.ink_xy[1], self.ink_xy[0]]
        return float((np.abs(cur - self.ink_val) < 14).mean()) >= INK_STILL

    # ---------------------------------------------------------------- состояние

    def moving(self, now: float) -> bool:
        """Надпись недавно была не на исходном месте (сцена движется)."""
        return now - self.moving_at < MOVING_HOLD

    @property
    def static(self) -> bool:
        return self.kind == "static"

    def where(self) -> Rect:
        """Рамка надписи на экране сейчас (по сглаженным углам)."""
        if self.static:
            return self.rect
        q = self.shown
        x0, y0 = q.min(0)
        x1, y1 = q.max(0)
        return int(math.floor(x0)), int(math.floor(y0)), int(math.ceil(x1 - x0)), int(math.ceil(y1 - y0))

    def placement(self, horizon: float = 0.0) -> Optional[np.ndarray]:
        """Преобразование кадра игры, на котором надпись прочитана, в экран сейчас (+ ``horizon``
        секунд вперёд по скорости). None — надпись потеряна."""
        if self.lost:
            return None
        if self.static:
            return np.eye(3)
        q = self.shown + self.vel * max(0.0, min(MAX_PREDICT, horizon))
        return homography4(self.full_rect, q)

    def _lose(self, now: float) -> None:
        if not self.lost:
            self.lost = True
            self.lost_at = now

    # ---------------------------------------------------------------- кадр

    def update(self, gray: Gray, now: float, fast: bool = False) -> None:
        """Новый кадр слежения. ``fast`` — догоняем по запасу кадров: без проверки туда-обратно и
        без сверки с исходным кадром (их сделает следующий настоящий кадр)."""
        if gray is self.last or not self.ok:
            return
        prev, self.last = self.last, gray
        dt = max(1e-3, now - self.at)
        self.at = now
        self.updates += 1
        if self.lost:
            self._recover(gray, now)
            return
        live = np.flatnonzero(self.alive)
        if len(live) < MIN_POINTS:
            self._lose(now)
            return
        p = self.pts[live]
        if unchanged(prev, gray, p).all():
            # вокруг надписи почти ничего не сдвинулось. Опорным остаётся прежний кадр: иначе
            # медленное движение (доля пикселя за кадр) не замечалось бы никогда и копилось
            self.last = prev
            if not self.static:
                self._smooth(now)               # камера остановилась: сглаженное положение догоняет
            return
        if self.static:
            self.ink_still = self._ink_here(gray)
            if self.ink_still:
                # буквы на месте (едет только фон под ними): надпись стоит, следить не за чем
                self.pts[live] = self.ref_pts[live]
                self.ncc = 1.0
                return
        guess = p
        if self.step is not None and len(self.step) == len(self.pts):
            # прогноз по скорости (с поправкой на паузу между кадрами — не больше чем вчетверо)
            guess = p + self.step[live] * min(4.0, dt / max(1e-3, self.step_dt))
        new, good = lk(prev, gray, p, guess=guess)
        if not good.all() and guess is not p:
            new2, good2 = lk(prev, gray, p, guess=p)   # прогноз подвёл (камера резко остановилась)
            fix = ~good & good2
            new[fix], good[fix] = new2[fix], True
        # обратно — от найденного места к исходному, с подсказкой: хватит полного разрешения
        if not fast:
            back, good_b = lk(gray, prev, new, guess=p, levels=1)
            good &= good_b & (np.sqrt(((back - p) ** 2).sum(1)) < FB_MAX)
        step = np.zeros_like(self.pts)
        step[live] = np.where(good[:, None], new - p, 0.0)
        self.step, self.step_dt = step, dt
        self.pts[live] = new
        self.alive[live[~good]] = False
        self._fit(gray, now, reseed=not fast)
        if not fast and not self.lost and now - self.refined_at >= REFINE_EVERY:
            self._refine(gray, now)

    def _fit(self, gray: Gray, now: float, reseed: bool = True) -> None:
        live = np.flatnonzero(self.alive)
        if len(live) < MIN_POINTS:
            self._lose(now)
            return
        H, inl, kind = estimate(self.ref_pts[live], self.pts[live], self.box, self._rng)
        if H is None:
            self._lose(now)
            return
        self.alive[live[~inl]] = False
        if self.alive.sum() < MIN_POINTS:
            self._lose(now)
            return
        if kind == "static":
            # всё на месте: точки ровно в исходные — без накопления дрожи
            self.pts[live[inl]] = self.ref_pts[live[inl]]
        self.H, self.kind = H, kind
        self._check(gray, now)
        if self.lost:
            return
        self._smooth(now)
        if reseed and self.alive.sum() < 0.6 * self.n0:
            self._reseed(gray)

    def _check(self, gray: Gray, now: float) -> None:
        """Сходство надписи на кадре с исходной: другая или загорожена — запоминаем когда."""
        q = project(self.H, self.grid)
        cur = sample(gray.level(0), q[:, 0], q[:, 1]).astype(np.float64)
        cur -= cur.mean()
        nrm = float(np.sqrt((cur ** 2).sum()))
        self.ncc = float((cur * self.tpl).sum() / nrm) if nrm > 1e-6 and self.tpl_norm > 1e-6 else 0.0
        if self.ncc < NCC_CHANGED:
            self.content_at = now
        if self.ncc < NCC_GONE and not self.static:
            self._lose(now)
        else:
            self.lost = False
            self.lost_at = None

    def _smooth(self, now: float) -> None:
        if self.static:
            self.filter.reset(self.full_rect, now)
            self.shown = self.full_rect.copy()
            self.vel = np.zeros_like(self.shown)
            return
        self.moving_at = now
        T = self.ref.matrix()
        Hf = T @ self.H @ np.linalg.inv(T)
        raw = project(Hf, self.full_rect)
        self.shown = self.filter(raw, now)
        self.vel = self.filter.dx if self.filter.dx is not None else np.zeros_like(raw)

    def _reseed(self, gray: Gray) -> None:
        """Точек осталось мало (ушли за край, загорожены): новые углы в нынешней рамке надписи,
        переведённые обратно в исходный кадр."""
        b = self.box
        q = project(self.H, [(b[0], b[1]), (b[2], b[1]), (b[2], b[3]), (b[0], b[3])])
        x0, y0 = q.min(0)
        x1, y1 = q.max(0)
        new = corners(gray, (x0, y0, x1, y1), n=MAX_POINTS)
        if not len(new):
            return
        live = self.pts[self.alive]
        if len(live):
            dist = np.sqrt(((new[:, None, :] - live[None]) ** 2).sum(2)).min(1)
            new = new[dist > 2.0]
        try:
            back = project(np.linalg.inv(self.H), new)
        except np.linalg.LinAlgError:
            return
        inside = (back[:, 0] >= b[0] - 2) & (back[:, 0] <= b[2] + 2) & (back[:, 1] >= b[1] - 2) & \
            (back[:, 1] <= b[3] + 2)
        new, back = new[inside], back[inside]
        room = MAX_POINTS - int(self.alive.sum())
        if room <= 0 or not len(new):
            return
        keep = self.alive
        self.ref_pts = np.concatenate([self.ref_pts[keep], back[:room]])
        self.pts = np.concatenate([self.pts[keep], new[:room].astype(np.float64)])
        self.alive = np.ones(len(self.pts), bool)
        self.n0 = max(self.n0, len(self.pts))

    def _refine(self, gray: Gray, now: float) -> None:
        """Сверить точки прямо с исходным кадром (ошибка слежения от кадра к кадру не копится).
        Окна точек на текущем кадре искажаются так же, как надпись, — сверка работает и при
        сильном приближении, повороте и перспективе."""
        self.refined_at = now
        if self.static:
            return
        live = np.flatnonzero(self.alive)
        ref = self.ref_pts[live]
        shape = jacobian(self.H, ref)
        scale = np.sqrt(np.abs(np.linalg.det(shape)))
        if not (0.35 <= float(scale.min()) and float(scale.max()) <= 3.0):
            return
        guess = project(self.H, ref)
        new, good = lk(self.ref, gray, ref, guess=guess, levels=2, shape=shape)
        near = np.sqrt(((new - guess) ** 2).sum(1)) < 3.0 * max(1.0, float(scale.max()))
        use = good & near
        if use.sum() >= 0.5 * len(live):
            self.pts[live[use]] = new[use]

    def _recover(self, gray: Gray, now: float) -> None:
        """Потерянная надпись: не вернулась ли она на прежнее место (её на миг загородили)."""
        guess = project(self.H, self.ref_pts)
        new, good = lk(self.ref, gray, self.ref_pts, guess=guess, levels=LEVELS,
                       shape=jacobian(self.H, self.ref_pts))
        if good.sum() < max(MIN_POINTS, 0.4 * len(good)):
            return
        H, inl, kind = estimate(self.ref_pts[good], new[good], self.box, self._rng)
        if H is None or inl.sum() < MIN_POINTS:
            return
        idx = np.flatnonzero(good)
        self.pts = new.astype(np.float64)
        self.alive = np.zeros(len(new), bool)
        self.alive[idx[inl]] = True
        self.H, self.kind = H, kind
        self.lost = False
        self._check(gray, now)
        if not self.lost:
            self.filter = OneEuro()
            self._smooth(now)


# ================================================================== перевод на месте надписи

def _coeffs(H: np.ndarray, src_xy: Tuple[float, float], dst_xy: Tuple[float, float]) -> Optional[tuple]:
    """Коэффициенты PIL PERSPECTIVE: пиксель результата (от ``dst_xy``) → пиксель источника (от ``src_xy``)."""
    try:
        Hi = np.linalg.inv(H)
    except np.linalg.LinAlgError:
        return None
    t_out = np.array([[1, 0, dst_xy[0]], [0, 1, dst_xy[1]], [0, 0, 1.0]])
    t_src = np.array([[1, 0, -src_xy[0]], [0, 1, -src_xy[1]], [0, 0, 1.0]])
    M = t_src @ Hi @ t_out
    if abs(M[2, 2]) < 1e-12:
        return None
    M = M / M[2, 2]
    return tuple(float(v) for v in M.ravel()[:8])


def _warp(img, size: Tuple[int, int], coeffs: tuple):
    from PIL import Image
    return img.transform(size, Image.PERSPECTIVE, coeffs, resample=Image.BILINEAR)


def _warp_rgba(img, size: Tuple[int, int], coeffs: tuple):
    """Перенос картинки с прозрачностью без тёмной каймы по краю (через премультипликацию)."""
    return _warp(img.convert("RGBa"), size, coeffs).convert("RGBA")


def _mask_img(mask):
    from PIL import Image
    return Image.fromarray(mask.astype(np.uint8) * 255, "L")


def _blur(a: np.ndarray, r: float) -> np.ndarray:
    from PIL import Image, ImageFilter
    if r <= 0.3:
        return a.astype(np.float32)
    return np.asarray(Image.fromarray(a, "RGB").filter(ImageFilter.GaussianBlur(r))).astype(np.float32)


def _majority(mask: np.ndarray, r: int, share: float = 0.45) -> np.ndarray:
    """Оставить только сплошные области маски (крошки и тонкие каёмки — прочь)."""
    if r <= 0 or not mask.any():
        return mask
    k = (2 * r + 1) ** 2
    return _box(mask.astype(np.float32), r) > share * k


def ink_gain(cur_rgb: np.ndarray, ink: np.ndarray, fg) -> Tuple[float, float, float]:
    """Поправка цвета букв на нынешнее освещение: каким цветом сейчас буквы оригинала (медиана по
    их пикселям) против цвета, с которого нарисован перевод. Если букв почти не видно (загорожены,
    исчезли) — без поправки."""
    if ink.sum() < 12:
        return 1.0, 1.0, 1.0
    fg = np.asarray(fg, np.float64)
    med = np.median(cur_rgb[ink].astype(np.float64), 0)
    g = np.clip((med + 8.0) / (fg + 8.0), 0.5, 2.0)
    target = np.clip(fg * g, 0, 255)
    near = np.sqrt(((cur_rgb[ink].astype(np.float64) - target) ** 2).sum(1)) < max(45.0, 0.3 * float(np.linalg.norm(target)))
    if near.mean() < 0.5:
        return 1.0, 1.0, 1.0
    return float(g[0]), float(g[1]), float(g[2])


def _rule(cur_rgb: np.ndarray, ref_rgb: np.ndarray, gain, r: float) -> np.ndarray:
    """Пиксели, где сцена не такая, как на исходном кадре: другой оттенок или яркость в разы
    (тень и свет меняют яркость, но не оттенок). Сравнение по размытым копиям."""
    c = _blur(np.ascontiguousarray(cur_rgb), r)
    e = _blur(np.ascontiguousarray(ref_rgb), r) * np.array(gain, np.float32)
    diff = np.abs(c - e).max(2)
    lc, le = c.sum(2) + 30.0, e.sum(2) + 30.0
    chroma = np.abs(c / lc[..., None] - e / le[..., None]).max(2)
    ratio = lc / le
    # общее освещение уже учтено поправкой ``gain`` — остаток больше чем в 1,6 раза уже не свет
    return (diff > 35) & ((chroma > 0.05) | (ratio < 0.55) | (ratio > 1.6))


def occlusion(cur_rgb: np.ndarray, ref_rgb: np.ndarray, valid: np.ndarray, gain, line_h: float) -> np.ndarray:
    """Где надпись чем-то загорожена: пиксели, где сцена сейчас не такая, как кадр, на котором надпись
    прочитана, перенесённый на её нынешнее место (с поправкой на общее освещение).

    Сплошные области ищутся по уменьшенной копии (крошки и каёмка от сдвига на пиксель по краю
    буквы — не в счёт), а граница уточняется по полному кадру — дыра повторяет форму того, что
    загородило надпись."""
    from .inline import _dilate, _erode
    h, w = valid.shape
    q = max(1, int(line_h // 14))
    hh, ww = h // q, w // q
    if hh < 2 or ww < 2:
        return np.zeros((h, w), bool)
    small = _rule(cur_rgb[:hh * q:q, :ww * q:q], ref_rgb[:hh * q:q, :ww * q:q], gain, max(0.8, line_h / q * 0.05))
    small &= valid[:hh * q:q, :ww * q:q]
    region = _majority(small, max(1, int(line_h / q / 6)))
    if not region.any():
        return np.zeros((h, w), bool)
    up = np.zeros((h, w), bool)
    big = np.repeat(np.repeat(region, q, 0), q, 1)
    up[:big.shape[0], :big.shape[1]] = big
    if q == 1:
        return up & valid
    fine = _rule(cur_rgb, ref_rgb, gain, 0.8)
    return ((fine & _dilate(up, q)) | _erode(up, q)) & valid


def _layers(patch, H: np.ndarray, size: Tuple[int, int], co: tuple, at: Tuple[int, int]):
    """Маски заплатки (стёртое, буквы оригинала, сама заплатка) на месте надписи: одним переносом."""
    from PIL import Image
    if co is None:                                      # без переноса — вырезка
        x0, y0 = at[0] - patch.x, at[1] - patch.y
        sl = (slice(y0, y0 + size[1]), slice(x0, x0 + size[0]))
        hole, ink = patch.hole[sl], patch.ink[sl]
        return hole, ink, np.ones_like(hole)
    m = np.stack([patch.hole, patch.ink, np.ones_like(patch.hole)], 2).astype(np.uint8) * 255
    out = np.asarray(_warp(Image.fromarray(m, "RGB"), size, co))
    return out[..., 0] > 90, out[..., 1] > 140, out[..., 2] > 0


def _scaled(img, gain):
    if gain == (1.0, 1.0, 1.0):
        return img
    from PIL import Image
    arr = np.asarray(img).astype(np.float32)
    arr[..., :3] = np.clip(arr[..., :3] * np.array(gain, np.float32), 0, 255)
    return Image.fromarray(arr.astype(np.uint8), "RGBA")


def place(patch, H: Optional[np.ndarray], canvas: Tuple[int, int], cur=None, ref=None, live: bool = True,
          check_occlusion: bool = True):
    """Заплатка перевода (нарисованная на кадре ``ref``, где надпись прочитана) на месте надписи на
    кадре ``cur``. ``H`` — преобразование кадра ``ref`` в экран (None — надпись на месте).

      * надпись на месте, фон под ней не менялся — заплатка как есть (без расчётов);
      * надпись на месте, а под ней едет сцена (``live``: субтитры, интерфейс поверх 3D) — буквы
        оригинала стираются по текущему кадру, сверху тот же русский текст;
      * надпись движется вместе со своим фоном (вывеска, табличка, экран в игре) — вся заплатка
        переносится с перспективой, цвет — по нынешнему освещению, где её загородили — дыры;
      * надпись движется, а фон за ней другой (бирка с именем над персонажем) — перенос текста,
        фон под стёртыми буквами — из текущего кадра.

    ``check_occlusion`` — искать, где надпись загорожена (следящий видит её не такой, как при
    прочтении); иначе — не тратить на это время.

    Возвращает :class:`~.inline.Patch` в координатах экрана или None (надпись вне кадра)."""
    from PIL import Image, ImageFilter
    from .inline import Patch, _dilate, _soften, inpaint
    W, Hh = canvas
    H = np.eye(3) if H is None else H
    pw, ph = patch.image.size
    quad = project(H, [(patch.x, patch.y), (patch.x + pw, patch.y), (patch.x + pw, patch.y + ph),
                       (patch.x, patch.y + ph)])
    x0, y0 = max(0, int(math.floor(quad[:, 0].min() + 1e-6))), max(0, int(math.floor(quad[:, 1].min() + 1e-6)))
    x1, y1 = min(W, int(math.ceil(quad[:, 0].max() - 1e-6))), min(Hh, int(math.ceil(quad[:, 1].max() - 1e-6)))
    if x1 - x0 < 2 or y1 - y0 < 2:
        return None
    size = (x1 - x0, y1 - y0)
    identity = bool(np.allclose(H, np.eye(3), atol=1e-6))
    layered = getattr(patch, "hole", None) is not None and getattr(patch, "text", None) is not None
    have_cur = cur is not None and cur.shape[0] >= y1 and cur.shape[1] >= x1
    if identity and not (live and have_cur and layered):
        return patch
    co = None if identity else _coeffs(H, (patch.x, patch.y), (x0, y0))
    if not identity and co is None:
        return None
    if not (have_cur and layered):
        return Patch(x0, y0, _warp_rgba(patch.image, size, co), dict(patch.style, warped=True))
    crop = np.ascontiguousarray(cur[y0:y1, x0:x1, 2::-1])
    holew, inkw, cover = _layers(patch, H, size, co, (x0, y0))
    scale = math.sqrt(abs(float(np.linalg.det(H[:2, :2])))) if not identity else 1.0
    lh = float(patch.style.get("ink") or 12) * max(0.3, scale)
    gain = ink_gain(crop, inkw, patch.style.get("fg") or (255, 255, 255))
    style = dict(patch.style, warped=not identity, gain=gain)
    if identity:
        text = patch.text.crop((x0 - patch.x, y0 - patch.y, x1 - patch.x, y1 - patch.y))
        refw = None
    else:
        text = None
        refw = None
        if ref is not None:
            rc = np.ascontiguousarray(ref[patch.y:patch.y + ph, patch.x:patch.x + pw, 2::-1])
            if rc.shape[:2] == (ph, pw):
                refw = np.asarray(_warp(Image.fromarray(rc, "RGB"), size, co))
    occ = None
    attached = False
    if refw is not None:
        around = cover & ~_dilate(holew, 2)
        if around.sum() >= 20:
            d = np.abs(crop[around].astype(np.float32) - refw[around].astype(np.float32) * np.array(gain, np.float32))
            attached = float(np.median(d.max(1))) < 28
        if check_occlusion:
            occ = occlusion(crop, refw, cover, gain, lh)
            if occ.any() and occ.sum() >= 0.85 * cover.sum():
                return None                             # надпись загорожена целиком
    if attached:
        # фон надписи едет вместе с ней (табличка): вся заплатка, как нарисована, с поправкой на свет
        # цвет заплатки определён везде (и там, где она прозрачна, — чистый фон): цвет и прозрачность
        # переносятся порознь (PIL сам домножил бы цвет на прозрачность — по краю букв вылезла бы
        # чёрная кайма), а прозрачность ниже поднимается на всё стёртое место
        out = _warp(patch.image.convert("RGB"), size, co).convert("RGBA")
        out.putalpha(_warp(patch.image.getchannel("A"), size, co))
        out = _scaled(out, gain)
        # стёртое место — сплошь непрозрачно: иначе по краю перенесённых букв проступал бы контур оригинала
        alpha = np.maximum(np.asarray(out)[..., 3], (_dilate(holew, 1) & cover).astype(np.uint8) * 255)
        style["attached"] = True
    else:
        if text is None:
            text = _warp_rgba(patch.text, size, co)
        text = _scaled(text, gain)
        hole = _dilate(holew, 1) & cover
        clean = crop
        if hole.any():
            q = 2 if lh >= 28 else 1                    # крупные буквы — стираем по уменьшенной копии
            if q > 1:
                hh, ww = crop.shape[0] // q, crop.shape[1] // q
                small = inpaint(crop[:hh * q:q, :ww * q:q], hole[:hh * q:q, :ww * q:q] |
                                hole[1:hh * q:q, 1:ww * q:q][:hh, :ww] if hh and ww else hole)
                up = np.repeat(np.repeat(small, q, 0), q, 1)
                fill = crop.copy()
                fill[:up.shape[0], :up.shape[1]] = up
                clean = np.where(hole[..., None], fill, crop)
            else:
                clean = inpaint(crop, hole)
            clean = _soften(clean, hole, max(1.0, lh * 0.1))
        out = Image.fromarray(clean, "RGB").convert("RGBA")
        out.alpha_composite(text)
        alpha = np.maximum(_dilate(hole, 1).astype(np.uint8) * 255, np.asarray(text)[..., 3])
    if occ is not None and occ.any():
        alpha = np.where(occ, 0, alpha)
        style["occluded"] = True
    out.putalpha(Image.fromarray(np.asarray(alpha, np.uint8), "L").filter(ImageFilter.GaussianBlur(0.6)))
    return Patch(x0, y0, out, style)
