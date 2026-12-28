import { useEffect, useLayoutEffect, useRef, useState, type CSSProperties, type ReactNode } from "react"

import { cn } from "@/lib/utils"
import { DotScene } from "./scene"

/* Колонка текста шапки совпадает с колонкой содержимого страницы (max 1120px, поля 40px). */
const COL = "max(40px, calc((100% - 1120px) / 2 + 40px))"

/** Шапка-сцена: кадр игры из точек на всю ширину, поверх — текст и окно диалога. */
export function SceneHeader({
  progress,
  rebuildKey,
  children,
  dialog,
  className,
}: {
  /** не задано — мир один раз проявляется; число 0…1 — проявлен на долю готовности */
  progress?: number | null
  /** сменился текст шапки — точки заново обходят его */
  rebuildKey?: string
  children?: ReactNode
  dialog?: ReactNode
  className?: string
}) {
  const host = useRef<HTMLDivElement>(null)
  const canvas = useRef<HTMLCanvasElement>(null)
  const scene = useRef<DotScene | null>(null)

  useEffect(() => {
    const s = new DotScene(host.current!, canvas.current!)
    scene.current = s
    return () => {
      s.destroy()
      scene.current = null
    }
  }, [])

  useEffect(() => {
    scene.current?.setTarget(progress === undefined ? null : progress ?? 0)
  }, [progress])

  useEffect(() => {
    // после шрифтов: ширина строк заголовка меняется
    const s = scene.current
    if (!s) return
    s.rebuild()
    document.fonts?.ready.then(() => s === scene.current && s.rebuild())
  }, [rebuildKey])

  return (
    <section
      ref={host}
      className={cn("relative h-[360px] shrink-0 overflow-hidden border-b border-hairline bg-carbon", className)}
      style={{ "--col": COL } as CSSProperties}
    >
      <canvas ref={canvas} aria-hidden className="absolute inset-0 block h-full w-full" />
      <div data-scene-text className="absolute top-8 right-(--col) left-(--col) z-[1]">
        {children}
      </div>
      {dialog}
    </section>
  )
}

/** Окно диалога, как в самой игре: внизу кадра. */
export function DialogBox({ who, meta, children }: { who?: ReactNode; meta?: ReactNode; children: ReactNode }) {
  return (
    <div
      data-scene-dialog
      className="absolute bottom-6 left-(--col) z-[1] w-[min(520px,48%)] min-w-[320px] rounded-lg bg-carbon/90 px-4 pt-3 pb-3.5 shadow-[inset_0_0_0_1px_var(--iron)]"
    >
      <div className="mb-1.5 flex items-center justify-between gap-3">
        <div className="relative h-4 min-w-0 flex-1 font-mono text-[12px] leading-4">{who}</div>
        {meta && <span className="hud-label shrink-0 truncate text-iron">{meta}</span>}
      </div>
      {children}
    </div>
  )
}

export interface DialogLine {
  en: string
  ru: string
  /** кто говорит: как в игре и по-русски */
  who?: [string, string]
}

const ROW = 24
const ease = (t: number) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2)
const rows = (n: HTMLElement) => {
  const r = document.createRange()
  r.selectNodeContents(n)
  return Math.round(r.getBoundingClientRect().height / ROW)
}

/** Реплика переводится на глазах: полоса идёт построчно, выше и левее — уже русский. */
export function TranslatingDialog({
  lines,
  meta,
  speed = 1600,
  hold = 2600,
}: {
  lines: DialogLine[]
  meta?: ReactNode
  speed?: number
  hold?: number
}) {
  const [i, setI] = useState(0)
  const line = lines.length ? lines[i % lines.length] : null
  const box = useRef<HTMLDivElement>(null)
  const en = useRef<HTMLDivElement>(null)
  const ru = useRef<HTMLDivElement>(null)
  const scan = useRef<HTMLSpanElement>(null)
  const whoEn = useRef<HTMLSpanElement>(null)
  const whoRu = useRef<HTMLSpanElement>(null)
  const key = line ? line.en + "\u0000" + line.ru : ""
  const cycle = lines.length > 1

  useLayoutEffect(() => {
    if (!line || !box.current || !en.current || !ru.current || !scan.current) return
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches
    const sweep = (q: number) => {
      const w = box.current!.clientWidth
      const n = Math.max(1, Math.min(2, Math.max(rows(en.current!), rows(ru.current!))))
      const r = Math.min(n - 1, Math.floor(q * n))
      const x = Math.round((q * n - r) * w)
      const y0 = r * ROW
      const y1 = y0 + ROW
      ru.current!.style.clipPath =
        q >= 1 ? "none" : `polygon(0 0, ${w}px 0, ${w}px ${y0}px, ${x}px ${y0}px, ${x}px ${y1}px, 0 ${y1}px)`
      en.current!.style.clipPath =
        q >= 1 ? "inset(0 0 100% 0)" : `polygon(${x}px ${y0}px, ${w}px ${y0}px, ${w}px 100%, 0 100%, 0 ${y1}px, ${x}px ${y1}px)`
      scan.current!.style.transform = `translate(${x}px, ${y0}px)`
      scan.current!.style.opacity = q > 0 && q < 1 ? "1" : "0"
      const swapped = q > 0 ? "1" : "0"
      if (whoRu.current) whoRu.current.style.opacity = swapped
      if (whoEn.current) whoEn.current.style.opacity = q > 0 ? "0" : "1"
    }
    sweep(reduced ? 1 : 0)
    let raf = 0
    const t0 = performance.now()
    const wait = reduced ? 0 : 700
    const tick = (now: number) => {
      const t = now - t0
      const k = reduced ? 1 : Math.min(1, Math.max(0, (t - wait) / speed))
      sweep(ease(k))
      if (k >= 1 && t > wait + speed + hold) {
        if (cycle) setI((v) => v + 1)
        return
      }
      if (k < 1 || cycle) raf = requestAnimationFrame(tick)
    }
    raf = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(raf)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, i, cycle, speed, hold])

  if (!line) return null
  return (
    <DialogBox
      meta={meta}
      who={
        line.who && (
          <>
            <span ref={whoEn} className="absolute top-0 left-0 truncate text-dim transition-opacity duration-200">
              {line.who[0]}
            </span>
            <span ref={whoRu} className="absolute top-0 left-0 truncate text-signal opacity-0 transition-opacity duration-200">
              {line.who[1]}
            </span>
          </>
        )
      }
    >
      <div ref={box} className="relative h-12 overflow-hidden text-[16px] leading-6">
        <div ref={en} className="absolute inset-0 line-clamp-2 text-dim">
          {line.en}
        </div>
        <div ref={ru} className="absolute inset-0 line-clamp-2 text-foreground" style={{ clipPath: "inset(0 100% 0 0)" }}>
          {line.ru}
        </div>
        <span ref={scan} aria-hidden className="absolute top-0 left-0 h-6 w-px bg-signal opacity-0" />
      </div>
    </DialogBox>
  )
}
