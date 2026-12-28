import { useState } from "react"
import { BroadcastIcon, CheckIcon, WarningIcon } from "@phosphor-icons/react"

import { Tag } from "@/components/hud"
import { api } from "@/lib/api"
import { hue, initials } from "@/lib/format"
import type { LibGame } from "@/lib/types"
import { cn } from "@/lib/utils"

/* Обложка игры: Steam, своя картинка или заглушка с инициалами (цвет — от названия).
   Нет интернета — обложка из кэша Steam через Python. */
export function Cover({ g, className, big }: { g: LibGame; className?: string; big?: boolean }) {
  const [state, setState] = useState({ key: g.cover, src: g.cover || null, failed: false })
  // другая обложка (сменили картинку) — начинаем заново
  if (state.key !== g.cover) setState({ key: g.cover, src: g.cover || null, failed: false })
  const { src, failed } = state
  const setSrc = (s: string) => setState((x) => ({ ...x, src: s }))
  const setFailed = (f: boolean) => setState((x) => ({ ...x, failed: f }))

  const onError = async () => {
    const data = g.appid && src === g.cover ? await api().game_cover(g.appid) : ""
    if (data) setSrc(data)
    else setFailed(true)
  }

  if (src && !failed)
    return (
      <img
        src={src}
        alt=""
        loading="lazy"
        draggable={false}
        onError={onError}
        className={cn("size-full object-cover", className)}
      />
    )
  const h = hue(g.title)
  return (
    <div
      className={cn("relative grid size-full place-items-center overflow-hidden", className)}
      style={{ background: `hsl(${h} 18% 8%)` }}
    >
      <span
        className={cn("font-mono font-semibold tracking-[0.06em]", big ? "text-[44px]" : "text-[28px]")}
        style={{ color: `hsl(${h} 42% 64%)` }}
      >
        {initials(g.title)}
      </span>
      <span className="hud-label absolute bottom-2 left-3">{g.engine_title || ""}</span>
    </div>
  )
}

export function StatusBadge({ g, className }: { g: LibGame; className?: string }) {
  const base = cn("bg-carbon/85 backdrop-blur-sm", className)
  if (g.russified && g.interrupted)
    return (
      <Tag tone="warn" className={base}>
        <WarningIcon />
        Не закончена
      </Tag>
    )
  if (g.russified && g.intact === false)
    return (
      <Tag tone="warn" className={base}>
        <WarningIcon />
        Перевод слетел
      </Tag>
    )
  if (g.russified)
    return (
      <Tag tone="ok" className={base}>
        <CheckIcon />
        На русском
      </Tag>
    )
  if (!g.supported)
    return (
      <Tag tone="live" className={base}>
        <BroadcastIcon />
        Оверлей
      </Tag>
    )
  return null
}

export const SOURCE_SHORT: Record<string, string> = {
  steam: "Steam",
  gog: "GOG",
  epic: "Epic",
  ubisoft: "Ubisoft",
  itch: "itch.io",
  xbox: "Game Pass",
  registry: "",
  folder: "",
  manual: "вручную",
  russified: "",
}

export const SOURCE_LONG: Record<string, string> = {
  steam: "Steam",
  gog: "GOG",
  epic: "Epic Games",
  ubisoft: "Ubisoft Connect",
  itch: "itch.io",
  xbox: "Game Pass / Microsoft Store",
  registry: "Установлена в Windows",
  folder: "Папка поиска",
  manual: "Добавлена вручную",
  russified: "Переводилась в программе",
}
