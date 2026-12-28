import {
  BroadcastIcon,
  ChatCircleDotsIcon,
  DownloadSimpleIcon,
  GameControllerIcon,
  GearSixIcon,
  StackIcon,
  TranslateIcon,
} from "@phosphor-icons/react"

import { cn } from "@/lib/utils"
import { setHelp, showPage, translatorLabel, updateNow, useApp, type Page } from "@/lib/store"

const MODE_SHORT = { machine: "машинный", local: "нейросеть на ПК", cloud: "облачная" } as const

const NAV: { page: Page; label: string; icon: typeof TranslateIcon }[] = [
  { page: "main", label: "Русификация", icon: TranslateIcon },
  { page: "games", label: "Мои игры", icon: GameControllerIcon },
  { page: "live", label: "Живой перевод", icon: BroadcastIcon },
  { page: "models", label: "Модели", icon: StackIcon },
  { page: "settings", label: "Настройки", icon: GearSixIcon },
]

/* Буква «Р» из точек — та же сетка, что у сцены в шапке. */
const LOGO = ["####.", "#...#", "#...#", "####.", "#....", "#....", "#...."]
function Logo() {
  return (
    <svg viewBox="0 0 24 24" className="size-6 shrink-0" aria-hidden>
      {LOGO.flatMap((row, j) =>
        [...row].map((c, i) => (c === "#" ? <circle key={`${i}-${j}`} cx={5 + i * 3.4} cy={2 + j * 3.4} r={1.3} fill="currentColor" /> : null))
      )}
    </svg>
  )
}

export function Sidebar() {
  const page = useApp((s) => s.page)
  const version = useApp((s) => s.init?.version)
  const liveOn = useApp((s) => !!s.liveSt?.running)
  const update = useApp((s) => s.update)
  const mode = useApp((s) => s.mode)
  const game = useApp((s) => s.game)
  const inRun = useApp((s) => s.inRun)
  const translator = useApp((s) => translatorLabel(s).node)
  const libCount = useApp((s) => s.lib.games.filter((g) => !g.hidden).length)

  const active = (p: Page) => p === page || (page === "run" && p === "main")

  return (
    <aside className="relative z-10 flex w-[240px] shrink-0 flex-col px-3 pt-5 pb-3">
      <div className="flex items-center gap-2.5 px-2 pb-6">
        <Logo />
        <span className="text-[16px] leading-5 text-foreground">Русификатор</span>
        <span className="hud-num ml-auto text-[12px] text-iron">{version || ""}</span>
      </div>

      <nav className="flex flex-col gap-0.5">
        {NAV.map((n) => {
          const Icon = n.icon
          const on = active(n.page)
          return (
            <button
              key={n.page}
              onClick={() => showPage(n.page)}
              className={cn(
                "flex h-9 items-center gap-2.5 rounded-lg px-2 text-left text-[14px] transition-colors duration-150",
                on ? "bg-panel text-foreground shadow-[inset_0_0_0_1px_var(--hairline)]" : "text-dim hover:text-foreground"
              )}
            >
              <Icon className="size-4 shrink-0" />
              <span className="truncate">{n.label}</span>
              {n.page === "games" && libCount > 0 && <span className="hud-num ml-auto text-[12px] text-iron">{libCount}</span>}
              {n.page === "live" && liveOn && (
                <span className="ml-auto inline-block size-1.5 animate-[live-blink_2.4s_ease-in-out_infinite] rounded-full bg-live" />
              )}
              {n.page === "main" && inRun && (
                <span className="ml-auto inline-block size-1.5 animate-[live-blink_1.6s_ease-in-out_infinite] rounded-full bg-signal" />
              )}
            </button>
          )
        })}
      </nav>

      <div className="flex-1" />

      {/* что сейчас выбрано — одним взглядом */}
      <div className="px-2 pb-3">
        <div className="hud-label mb-2 text-iron">Сейчас</div>
        <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 font-mono text-[12px] leading-4">
          <dt className="text-iron">игра</dt>
          <dd className="truncate text-right text-dim" title={game?.name}>
            {game?.name || "—"}
          </dd>
          <dt className="text-iron">способ</dt>
          <dd className="truncate text-right text-dim">{MODE_SHORT[mode]}</dd>
          <dt className="text-iron">переводчик</dt>
          <dd className="truncate text-right text-dim">{translator}</dd>
          <dt className="text-iron">живой</dt>
          <dd className={cn("text-right", liveOn ? "text-live" : "text-dim")}>{liveOn ? "включён" : "выключен"}</dd>
        </dl>
      </div>

      <div className="flex flex-col gap-1 border-t border-hairline pt-3">
        {update?.available && (
          <button
            onClick={updateNow}
            className="flex items-center gap-2.5 rounded-lg p-2 text-left text-dim shadow-[inset_0_0_0_1px_var(--hairline)] transition-colors hover:bg-panel"
          >
            <DownloadSimpleIcon className="size-4 shrink-0" />
            <span className="min-w-0">
              <span className="block text-[14px] text-foreground">Вышла версия {update.version}</span>
              <span className="hud-label block">{update.one_click ? "обновить сейчас" : "скачать с GitHub"}</span>
            </span>
          </button>
        )}
        <button
          onClick={() => setHelp(true)}
          className="flex h-9 items-center gap-2.5 rounded-lg px-2 text-left text-[14px] text-dim transition-colors hover:text-foreground"
        >
          <ChatCircleDotsIcon className="size-4 shrink-0" />
          Помощь
        </button>
      </div>
    </aside>
  )
}
