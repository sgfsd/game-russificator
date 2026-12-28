import { useMemo } from "react"
import {
  ArrowsClockwiseIcon,
  EyeSlashIcon,
  GameControllerIcon,
  MagnifyingGlassIcon,
  PackageIcon,
  PlusIcon,
  XIcon,
} from "@phosphor-icons/react"

import { Button } from "@/components/ui/button"
import { InputGroup, InputGroupAddon, InputGroupButton, InputGroupInput } from "@/components/ui/input-group"
import { Empty, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from "@/components/ui/empty"
import { Spinner } from "@/components/ui/spinner"
import { Tip } from "@/components/bits"
import { PageHeader, Wrap } from "@/components/hud"
import { Cover, SOURCE_SHORT, StatusBadge } from "@/components/Cover"
import {
  addGameFolder,
  gameKind,
  loadLibrary,
  openGame,
  openImport,
  setLibFilter,
  setLibSearch,
  useApp,
} from "@/lib/store"
import type { LibGame } from "@/lib/types"
import { cn } from "@/lib/utils"

const FILTERS: [string, string][] = [
  ["all", "Все"],
  ["supported", "Можно русифицировать"],
  ["russified", "Русифицированы"],
  ["overlay", "Только оверлей"],
]

export function GamesPage() {
  const lib = useApp((s) => s.lib)

  const { counts, list } = useMemo(() => {
    const counts: Record<string, number> = { all: 0, supported: 0, russified: 0, overlay: 0, hidden: 0 }
    for (const g of lib.games) {
      if (g.hidden) {
        counts.hidden++
        continue
      }
      counts.all++
      counts[gameKind(g)]++
    }
    counts.supported += counts.russified
    // вернули последнюю скрытую — назад ко всем
    const filter = lib.filter === "hidden" && !counts.hidden ? "all" : lib.filter
    const q = lib.search.trim().toLowerCase()
    const list = lib.games.filter((g) => {
      if (q && !String(g.title).toLowerCase().includes(q) && !String(g.path).toLowerCase().includes(q)) return false
      if (filter === "hidden") return !!g.hidden
      if (g.hidden) return false
      const k = gameKind(g)
      if (filter === "supported") return g.supported || g.russified
      if (filter === "russified") return k === "russified"
      if (filter === "overlay") return k === "overlay"
      return true
    })
    return { counts, list }
  }, [lib.games, lib.filter, lib.search])

  const filter = lib.filter === "hidden" && !counts.hidden ? "all" : lib.filter
  const empty = !list.length && !(lib.scanning && !lib.games.length)

  return (
    <Wrap>
      <PageHeader
        kicker="Steam · GOG · Epic · Game Pass · itch.io"
        title={
          <>
            Мои игры {counts.all > 0 && <span className="hud-num text-iron">{counts.all}</span>}
          </>
        }
      >
        Игры на этом компьютере — Steam, GOG, Epic, Game Pass и другие. Выберите игру и русифицируйте её в пару кликов. Нет в
        списке — добавьте папку игры вручную.
      </PageHeader>

      <div className="flex flex-wrap items-center gap-3">
        <InputGroup className="h-9 w-[260px]">
          <InputGroupAddon>
            <MagnifyingGlassIcon />
          </InputGroupAddon>
          <InputGroupInput
            value={lib.search}
            placeholder="Поиск по названию"
            spellCheck={false}
            onChange={(e) => setLibSearch(e.target.value)}
          />
          {lib.search && (
            <InputGroupAddon align="inline-end">
              <InputGroupButton size="icon-xs" aria-label="Очистить" onClick={() => setLibSearch("")}>
                <XIcon />
              </InputGroupButton>
            </InputGroupAddon>
          )}
        </InputGroup>
        <div className="flex flex-wrap gap-2">
          {FILTERS.map(([id, title]) => (
            <FilterButton key={id} on={filter === id} count={counts[id]} onClick={() => setLibFilter(id)}>
              {title}
            </FilterButton>
          ))}
          {counts.hidden > 0 && (
            <FilterButton on={filter === "hidden"} count={counts.hidden} onClick={() => setLibFilter("hidden")}>
              <EyeSlashIcon className="size-3.5" />
              Скрытые
            </FilterButton>
          )}
        </div>
      </div>

      <div className="mt-4 flex flex-wrap items-center justify-between gap-3">
        <div className="hud-num flex items-center gap-2 text-[12px] text-faint">
          {lib.statusBusy && <Spinner className="size-3.5 text-signal" />}
          <span>{lib.status}</span>
        </div>
        <div className="flex items-center gap-2">
          <Tip text="Найти игры заново">
            <Button variant="ghost" size="icon" aria-label="Найти игры заново" onClick={() => loadLibrary(true)}>
              <ArrowsClockwiseIcon className={cn(lib.statusBusy && "animate-spin")} />
            </Button>
          </Tip>
          <Button variant="outline" onClick={addGameFolder}>
            <PlusIcon />
            Добавить папку игры
          </Button>
          <Button onClick={() => openImport("")}>
            <PackageIcon />
            Установить русификатор из архива
          </Button>
        </div>
      </div>

      {list.length > 0 && (
        <div className="mt-4 grid grid-cols-[repeat(auto-fill,minmax(240px,1fr))] gap-3">
          {list.map((g) => (
            <GameCard key={g.path} g={g} />
          ))}
        </div>
      )}

      {lib.scanning && !lib.games.length && (
        <div className="mt-4 grid grid-cols-[repeat(auto-fill,minmax(240px,1fr))] gap-3">
          {Array.from({ length: 8 }, (_, i) => (
            <div key={i} className="rounded-lg p-3 shadow-[inset_0_0_0_1px_var(--hairline)]">
              <div className="aspect-[460/215] animate-pulse rounded-[4px] bg-white/[0.03]" />
              <div className="flex flex-col gap-2 px-1 pt-3">
                <div className="h-3.5 w-3/4 rounded-full bg-white/[0.05]" />
                <div className="h-3 w-1/3 rounded-full bg-white/[0.04]" />
              </div>
            </div>
          ))}
        </div>
      )}

      {empty && (
        <Empty className="mt-6 rounded-lg border border-dashed border-hairline py-14">
          <EmptyHeader>
            <EmptyMedia variant="icon">
              <GameControllerIcon />
            </EmptyMedia>
            <EmptyTitle>{lib.games.length ? "Ничего не найдено" : "Игры не найдены"}</EmptyTitle>
            <EmptyDescription>
              {lib.games.length
                ? "Попробуйте другой запрос или фильтр."
                : "Добавьте папку игры вручную или укажите папки для поиска в настройках."}
            </EmptyDescription>
          </EmptyHeader>
        </Empty>
      )}
    </Wrap>
  )
}

function FilterButton({
  on,
  count,
  onClick,
  children,
}: {
  on: boolean
  count?: number
  onClick: () => void
  children: React.ReactNode
}) {
  return (
    <button
      onClick={onClick}
      className={cn(
        "inline-flex h-9 items-center gap-2 rounded-lg px-3 text-[13px] transition-colors",
        on
          ? "bg-raised text-foreground shadow-[inset_0_0_0_1px_var(--iron)]"
          : "text-dim shadow-[inset_0_0_0_1px_var(--hairline)] hover:text-foreground"
      )}
    >
      {children}
      {!!count && <span className={cn("hud-num text-[12px]", on ? "text-dim" : "text-iron")}>{count}</span>}
    </button>
  )
}

function GameCard({ g }: { g: LibGame }) {
  const src = (g.sources || [g.source || ""])
    .map((x) => SOURCE_SHORT[x] ?? x)
    .filter(Boolean)
    .join(" · ")
  return (
    <button
      onClick={() => openGame(g)}
      title={g.path}
      className="group flex flex-col rounded-lg p-3 text-left shadow-[inset_0_0_0_1px_var(--hairline)] transition-[background-color,box-shadow] duration-200 hover:bg-white/[0.015] hover:shadow-[inset_0_0_0_1px_var(--iron)] focus-visible:outline-1 focus-visible:outline-ring"
    >
      <div className="relative aspect-[460/215] overflow-hidden rounded-[4px] bg-raised outline outline-1 -outline-offset-1 outline-white/[0.08]">
        <Cover g={g} />
        <StatusBadge g={g} className="absolute top-2 left-2" />
      </div>
      <div className="flex flex-col gap-0.5 px-1 pt-3 pb-0.5">
        <div className="truncate text-[16px] leading-6 text-foreground">{g.title}</div>
        <div className="flex min-w-0 items-center justify-between gap-2 font-mono text-[12px]">
          <span className={cn("truncate", g.supported ? "text-dim" : "text-iron")}>{g.engine_title || "?"}</span>
          <span className="truncate text-iron">{src}</span>
        </div>
      </div>
    </button>
  )
}
