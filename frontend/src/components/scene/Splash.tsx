import { useEffect, useRef, useState } from "react"

import { useApp } from "@/lib/store"
import { cn } from "@/lib/utils"
import { DotScene } from "./scene"

/* Заставка при запуске: ночной кадр из точек проявляется слева направо, потом окно.
   Пропускается щелчком или любой клавишей; выключается в настройках (хранится в окне, localStorage). */

const KEY = "russificator.splash"
const SHOW_MS = 1900 // сколько кадр стоит, если программа уже загрузилась
const MAX_WAIT = 8000 // дольше программа не грузится — заставка всё равно уходит

export function splashEnabled() {
  try {
    return localStorage.getItem(KEY) !== "off"
  } catch {
    return true
  }
}

export function setSplashEnabled(on: boolean) {
  try {
    localStorage.setItem(KEY, on ? "on" : "off")
  } catch {
    /* окно без хранилища — заставка останется включённой */
  }
}

export function Splash() {
  const [show] = useState(splashEnabled)
  const [fading, setFading] = useState(false)
  const [gone, setGone] = useState(false)
  const host = useRef<HTMLDivElement>(null)
  const canvas = useRef<HTMLCanvasElement>(null)

  useEffect(() => {
    if (!show || !host.current || !canvas.current) return
    const scene = new DotScene(host.current, canvas.current)
    scene.setTarget(null)
    const t0 = performance.now()
    let done = false
    const leave = () => {
      if (done) return
      done = true
      setFading(true)
    }
    const timer = setInterval(() => {
      const t = performance.now() - t0
      if ((t > SHOW_MS && useApp.getState().booted) || t > MAX_WAIT) leave()
    }, 100)
    window.addEventListener("keydown", leave)
    return () => {
      clearInterval(timer)
      scene.destroy()
      window.removeEventListener("keydown", leave)
    }
  }, [show])

  if (!show || gone) return null
  return (
    <div
      ref={host}
      aria-hidden
      onClick={() => setFading(true)}
      onTransitionEnd={() => fading && setGone(true)}
      className={cn(
        "fixed inset-0 z-[100] cursor-default bg-carbon transition-opacity duration-500 ease-out",
        fading ? "pointer-events-none opacity-0" : "opacity-100"
      )}
    >
      <canvas ref={canvas} className="absolute inset-0 block h-full w-full" />
      <div data-scene-text className="absolute top-12 left-12">
        <div className="text-[44px] leading-[48px] tracking-[-0.02em] text-foreground">Русификатор</div>
        <div className="mt-2 text-[16px] leading-6 text-dim">Игры на русском</div>
      </div>
    </div>
  )
}
