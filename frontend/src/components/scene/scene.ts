/* Кадр игры из точек: ночь, луна, холмы, дом с горящим окном, путник с фонарём.
   Сетка с постоянным шагом S (CSS-пиксели), центры точек — ровно в пиксели экрана,
   радиус — из LEVELS ступеней. Шире окно — мир открывается шире, точки не растягиваются.

   Показ: «intro» — мир один раз проявляется слева направо; «progress» — проявлен ровно
   на долю готовности перевода, остальное тусклое, кромка — пунктир цвета способа. */

const S = 6
const LEVELS = 7
const RAD = Array.from({ length: LEVELS }, (_, i) => 0.55 + i * 0.36)
const TAU = Math.PI * 2
const INTRO_MS = 1400

function rng(seed: number) {
  return () => {
    seed |= 0
    seed = (seed + 0x6d2b79f5) | 0
    let t = Math.imul(seed ^ (seed >>> 15), 1 | seed)
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}

/* одномерный шум значений с октавами: сцена одинакова при каждом запуске */
function noise(seed: number) {
  const r = rng(seed)
  const P = new Uint8Array(512)
  const G = new Float32Array(256)
  for (let i = 0; i < 256; i++) {
    P[i] = i
    G[i] = r()
  }
  for (let i = 255; i > 0; i--) {
    const j = Math.floor(r() * (i + 1))
    ;[P[i], P[j]] = [P[j], P[i]]
  }
  for (let i = 0; i < 256; i++) P[i + 256] = P[i]
  const h = (i: number) => G[P[i & 255]]
  const n = (x: number) => {
    const i = Math.floor(x)
    const f = x - i
    const u = f * f * (3 - 2 * f)
    return h(i) + (h(i + 1) - h(i)) * u
  }
  return (x: number, oct = 3) => {
    let s = 0
    let a = 0.5
    let f = 1
    for (let o = 0; o < oct; o++) {
      s += a * n(x * f)
      a *= 0.5
      f *= 2
    }
    return s / (1 - Math.pow(0.5, oct))
  }
}

function hash(i: number, j: number, k = 0) {
  let h = Math.imul(i, 374761393) + Math.imul(j, 668265263) + Math.imul(k, 2246822519 | 0)
  h = Math.imul(h ^ (h >>> 13), 1274126177)
  return ((h ^ (h >>> 16)) >>> 0) / 4294967296
}

const ridgeFar = noise(11)
const ridgeNear = noise(29)
const crater = noise(53)

export interface Layout {
  /** правая граница окна диалога: путник встаёт справа от него */
  dialogRight: number
  /** правая и нижняя граница текста шапки: звёзды и луна его обходят */
  textRight: number
  textBottom: number
}

function brightness(W: number, H: number, L: Layout) {
  const cols = Math.ceil(W / S)
  const rows = Math.ceil(H / S)
  const B = new Float32Array(cols * rows)
  const hor = Math.min(H * 0.7, H - 100)
  const K = 1.5 // масштаб фигур
  const moon = { x: Math.max(W - 140, L.textRight + 90), y: Math.min(96, hor * 0.4), r: 44 }
  const heroX = Math.min(L.dialogRight + 110, W - 280)
  const houseX = Math.max(heroX + 200, W - 380)
  // дальний хребет: низкий слева (под заголовком), выше справа
  const rise = (x: number) => 0.35 + 0.65 * Math.min(1, Math.max(0, (x - 360) / 600))
  const farY = (x: number) => hor - 18 - 70 * rise(x) * (1 - Math.abs(2 * ridgeFar(x * 0.0042 + 3) - 1))
  const nearY = (x: number) => hor + 26 - 26 * ridgeNear(x * 0.0065 + 7)
  const heroBase = nearY(heroX) + 2
  const heroTop = heroBase - 58 * K
  const lamp = { x: heroX + 19 * K, y: heroBase - 32 * K }
  const hb = farY(houseX) + 6
  const showHouse = houseX < W - 60 && houseX - heroX > 140

  for (let j = 0; j < rows; j++)
    for (let i = 0; i < cols; i++) {
      const x = i * S + S / 2
      const y = j * S + S / 2
      let b = 0
      // звёзды — только в небе и не под текстом
      if (y < hor - 80 && !(x < L.textRight + 24 && y < L.textBottom + 16) && hash(i, j) < 0.012) b = 0.22 + hash(i, j, 1) * 0.4
      // луна: шар со светом слева сверху и кратерами
      const dx = (x - moon.x) / moon.r
      const dy = (y - moon.y) / moon.r
      const d2 = dx * dx + dy * dy
      if (d2 < 1) {
        const nz = Math.sqrt(1 - d2)
        const l = Math.max(0, -dx * 0.45 - dy * 0.35 + nz * 0.82)
        b = Math.max(b, 0.2 + 0.8 * l - (crater(x * 0.09 + y * 0.05) - 0.5) * 0.35)
      }
      // дальний хребет: светлый гребень, под ним редкая фактура
      const fy = farY(x)
      if (y > fy - 1) {
        const d = y - fy
        b = Math.max(b, 0.5 * Math.exp(-d / 7) + (hash(i, j, 4) < 0.07 * Math.exp(-d / 40) ? 0.14 : 0))
      }
      // дом с горящим окном
      if (showHouse) {
        const hx = x - houseX
        if (Math.abs(hx) <= 30 && y > hb - 34 && y <= hb) b = Math.max(b, hx > 0 ? 0.4 : 0.22)
        if (y > hb - 62 && y <= hb - 34 && Math.abs(hx) <= (36 * (y - (hb - 62))) / 28) b = Math.max(b, hx > 0 ? 0.6 : 0.36)
        if (hx > 15 && hx < 24 && y > hb - 70 && y <= hb - 48) b = Math.max(b, 0.42)
        if (Math.abs(hx + 10) <= 6 && y > hb - 25 && y <= hb - 13) b = 1
        if (Math.abs(hx - 12) <= 5 && y > hb - 18 && y <= hb) b = 0.02
      }
      // ближний холм: гребень и редкая трава, дальний хребет за ним гаснет
      const ny = nearY(x)
      if (y > ny - 1) {
        const d = y - ny
        b = 0.55 * Math.exp(-d / 8) + (hash(i, j, 2) < 0.1 ? 0.13 : 0)
      }
      // ёлки на ближнем холме
      const tc = Math.round(x / 60)
      const tx = tc * 60 + (hash(tc, 7) - 0.5) * 24
      const th = 34 + hash(tc, 9) * 30
      if (hash(tc, 3) < 0.5 && Math.abs(tx - heroX) > 70 && tx > L.dialogRight + 24) {
        const tb = nearY(tx) + 4
        const ty = tb - th
        if (y > ty && y < tb && Math.abs(x - tx) < (y - ty) * 0.34 + 1) b = Math.max(b, x > tx ? 0.48 : 0.26)
      }
      // путник в плаще с фонарём
      const px = x - heroX
      if (Math.hypot(px, y - (heroTop + 7 * K)) < 7 * K) b = Math.max(b, px > 0 ? 0.8 : 0.5)
      if (y > heroTop + 13 * K && y < heroBase && Math.abs(px) < (4 + ((y - heroTop - 13 * K) * 0.2) / K) * K)
        b = Math.max(b, px > 2 ? 0.72 : 0.4)
      if (px > 5 * K && px < 17 * K && Math.abs(y - (lamp.y - 7 * K + (px - 5 * K) * 0.55)) < 3.5) b = Math.max(b, 0.55)
      const ld = Math.hypot(x - lamp.x, y - lamp.y)
      if (ld < 6 * K) b = 1
      else if (ld < 90 && y > ny - 2) b = Math.min(1, b + 0.4 * (1 - ld / 90)) // свет фонаря на траве
      B[j * cols + i] = Math.min(1, b)
    }
  return { B, cols, rows }
}

function renderLayer(W: number, H: number, L: Layout, dpr: number) {
  const c = document.createElement("canvas")
  c.width = Math.round(W * dpr)
  c.height = Math.round(H * dpr)
  const ctx = c.getContext("2d")!
  const buckets: [number, number][][] = Array.from({ length: LEVELS }, () => [])
  const { B, cols, rows } = brightness(W, H, L)
  for (let j = 0; j < rows; j++)
    for (let i = 0; i < cols; i++) {
      const b = B[j * cols + i]
      if (b < 0.07) continue
      // одинаковая яркость → одинаковая точка, центр — ровно в пиксель
      buckets[Math.min(LEVELS - 1, Math.floor(b * LEVELS))].push([
        Math.round((i * S + S / 2) * dpr),
        Math.round((j * S + S / 2) * dpr),
      ])
    }
  ctx.fillStyle = "#f3f3f3"
  buckets.forEach((list, k) => {
    const r = RAD[k] * dpr
    ctx.beginPath()
    for (const [x, y] of list) {
      ctx.moveTo(x + r, y)
      ctx.arc(x, y, r, 0, TAU)
    }
    ctx.fill()
  })
  return c
}

const ease = (t: number) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2)

/** Текст и окно диалога внутри шапки помечены data-scene-text / data-scene-dialog. */
function measure(host: HTMLElement): Layout {
  const r0 = host.getBoundingClientRect()
  let textRight = 0
  let textBottom = 0
  const grow = (b: DOMRect) => {
    if (!b.width || !b.height) return
    textRight = Math.max(textRight, b.right - r0.left)
    textBottom = Math.max(textBottom, b.bottom - r0.top)
  }
  host.querySelectorAll<HTMLElement>("[data-scene-text]").forEach((root) => {
    // строки текста, а не рамки блоков: блок может тянуться на всю ширину
    const walk = document.createTreeWalker(root, NodeFilter.SHOW_TEXT)
    const rg = document.createRange()
    for (let t = walk.nextNode(); t; t = walk.nextNode()) {
      if (!t.textContent?.trim()) continue
      rg.selectNodeContents(t)
      for (const b of rg.getClientRects()) grow(b)
    }
    // кнопки и прочие элементы управления — целиком
    root.querySelectorAll("button, input").forEach((el) => grow(el.getBoundingClientRect()))
  })
  const d = host.querySelector<HTMLElement>("[data-scene-dialog]")
  const dialogRight = d ? d.getBoundingClientRect().right - r0.left : r0.width * 0.3
  return { dialogRight, textRight, textBottom }
}

export class DotScene {
  private layer: HTMLCanvasElement | null = null
  private W = 0
  private H = 0
  private dpr = 1
  private intro = 0
  private target: number | null = null
  private shown = 0
  private raf = 0
  private ro: ResizeObserver
  private host: HTMLElement
  private canvas: HTMLCanvasElement
  private reduced: boolean

  constructor(host: HTMLElement, canvas: HTMLCanvasElement) {
    this.host = host
    this.canvas = canvas
    this.reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches
    // перерисовка при любом изменении размера — без растяжения
    this.ro = new ResizeObserver(() => this.rebuild())
    this.ro.observe(host)
  }

  /** null — один раз проявить весь мир; число 0…1 — проявить на эту долю. */
  setTarget(t: number | null) {
    if (t != null && this.target == null && this.reduced) this.shown = t
    this.target = t == null ? null : Math.max(0, Math.min(1, t))
    this.kick()
  }

  /** Перемерить текст и окно диалога (сменилась игра, заголовок). */
  rebuild() {
    const W = this.host.clientWidth
    const H = this.host.clientHeight
    if (!W || !H) return
    this.W = W
    this.H = H
    this.dpr = window.devicePixelRatio || 1
    this.canvas.width = Math.round(W * this.dpr)
    this.canvas.height = Math.round(H * this.dpr)
    this.layer = renderLayer(W, H, measure(this.host), this.dpr)
    this.draw(performance.now())
    this.kick()
  }

  destroy() {
    cancelAnimationFrame(this.raf)
    this.raf = 0
    this.ro.disconnect()
  }

  private kick() {
    if (!this.raf) this.raf = requestAnimationFrame(this.frame)
  }

  private frame = (now: number) => {
    this.raf = 0
    if (this.draw(now)) this.kick()
  }

  /** Рисует кадр; true — анимация ещё идёт. */
  private draw(now: number) {
    if (!this.layer) return false
    const ctx = this.canvas.getContext("2d")!
    ctx.setTransform(1, 0, 0, 1, 0, 0)
    ctx.clearRect(0, 0, this.canvas.width, this.canvas.height)
    let edge: number
    let busy: boolean
    if (this.target == null) {
      if (!this.intro) this.intro = now
      const k = this.reduced ? 1 : Math.min(1, Math.max(0, (now - this.intro) / INTRO_MS))
      edge = ease(k)
      busy = k < 1
    } else {
      const d = this.target - this.shown
      this.shown = Math.abs(d) < 0.0005 || this.reduced ? this.target : this.shown + d * 0.08
      edge = this.shown
      busy = this.shown !== this.target
      ctx.globalAlpha = 0.22
      ctx.drawImage(this.layer, 0, 0)
      ctx.globalAlpha = 1
    }
    const X = Math.round(this.W * edge * this.dpr)
    if (X > 0) ctx.drawImage(this.layer, 0, 0, X, this.canvas.height, 0, 0, X, this.canvas.height)
    if (edge > 0 && edge < 1) {
      // кромка: пунктир цвета способа по шагу сетки
      ctx.fillStyle = getComputedStyle(this.host).getPropertyValue("--signal").trim() || "#f3f3f3"
      const gx = Math.round((Math.floor((this.W * edge) / S) * S + S / 2) * this.dpr)
      const w = Math.max(1, Math.round(this.dpr))
      for (let y = S / 2; y < this.H; y += S * 2)
        ctx.fillRect(gx - Math.floor(w / 2), Math.round(y * this.dpr), w, Math.max(1, Math.round(this.dpr * 2)))
    }
    return busy
  }
}
