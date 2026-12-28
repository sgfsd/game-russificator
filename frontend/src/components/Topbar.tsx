import { useShallow } from "zustand/react/shallow"

import { cn } from "@/lib/utils"
import { runInfo, showPage, useApp, type Page } from "@/lib/store"

const TITLE: Record<Page, string> = {
  main: "Русификация",
  run: "Перевод",
  games: "Мои игры",
  live: "Живой перевод",
  models: "Модели",
  settings: "Настройки",
}

/* Верхняя полоса: где я и что сейчас происходит. Во время перевода статус — с полосой готовности. */
export function Topbar() {
  const page = useApp((s) => s.page)
  return (
    <header className="relative z-20 grid h-[52px] shrink-0 grid-cols-[1fr_auto_1fr] items-center border-b border-hairline px-6">
      <div className="flex min-w-0 items-center gap-2 text-[14px] text-dim">
        {page === "run" ? (
          <>
            <button onClick={() => showPage("main")} className="transition-colors hover:text-foreground">
              Русификация
            </button>
            <span className="text-iron">/</span>
            <span className="text-foreground">Перевод</span>
          </>
        ) : (
          <span className="text-foreground">{TITLE[page]}</span>
        )}
      </div>
      <Island />
      <div />
    </header>
  )
}

function Island() {
  const page = useApp((s) => s.page)
  const inRun = useApp((s) => s.inRun)
  const fraction = useApp((s) => s.run.fraction)
  const progTitle = useApp((s) => s.run.progTitle)
  const result = useApp((s) => s.run.result)
  const liveOn = useApp((s) => !!s.liveSt?.running)
  const game = useApp((s) => s.game)
  const info = useApp(useShallow(runInfo))

  let pip = "bg-iron"
  let text = "Выберите игру"
  let title: string | undefined
  if (inRun) {
    pip = "bg-signal"
    text = fraction == null ? progTitle : `Перевод · ${Math.floor(fraction * 100)}%`
  } else if (result && page === "run") {
    pip = result.kind === "ok" ? "bg-ok" : result.kind === "warn" ? "bg-warn" : "bg-destructive"
    text = result.kind === "ok" ? "Перевод готов" : result.kind === "warn" ? "Готово с замечаниями" : "Перевод не удался"
  } else if (liveOn && page === "live") {
    pip = "bg-live"
    text = "Живой перевод включён"
  } else if (game && info.can) {
    pip = "bg-ok"
    text = "Готово к запуску"
  } else if (game) {
    pip = "bg-warn"
    text = "Не всё готово"
    title = info.hint
  }

  const clickable = inRun && page !== "run"
  return (
    <button
      type="button"
      disabled={!clickable}
      title={clickable ? "Открыть ход перевода" : title}
      onClick={() => showPage("run")}
      className={cn(
        "flex h-7 items-center gap-2 rounded-lg px-3 font-mono text-[12px] whitespace-nowrap text-dim shadow-[inset_0_0_0_1px_var(--hairline)] transition-colors",
        clickable && "hover:text-foreground"
      )}
    >
      <span className={cn("size-1.5 rounded-full", pip)} />
      <span className={cn(inRun && "status-shimmer")}>{text}</span>
      {inRun && (
        <span className="h-[2px] w-20 overflow-hidden rounded-full bg-hairline">
          {fraction == null ? (
            <span className="bar-indeterminate block h-full w-full" />
          ) : (
            <span className="block h-full rounded-full bg-signal transition-[width] duration-500 ease-out" style={{ width: fraction * 100 + "%" }} />
          )}
        </span>
      )}
    </button>
  )
}
