import { useEffect, useRef, useState } from "react"
import {
  ArrowCounterClockwiseIcon,
  CheckCircleIcon,
  CheckIcon,
  CopyIcon,
  FolderOpenIcon,
  LifebuoyIcon,
  PackageIcon,
  StopIcon,
  WarningIcon,
  XCircleIcon,
} from "@phosphor-icons/react"
import { useShallow } from "zustand/react/shallow"

import { Button } from "@/components/ui/button"
import { Meter, Msg, Panel, Stat, Wrap } from "@/components/hud"
import { DialogBox, SceneHeader } from "@/components/scene/Scene.tsx"
import { api } from "@/lib/api"
import { num, pad2 } from "@/lib/format"
import {
  STAGES,
  copyReport,
  copyText,
  isGpuTrouble,
  leaveResult,
  openExport,
  openGpuHelp,
  restoreGame,
  stopRun,
  translatorLabel,
  useApp,
} from "@/lib/store"
import { cn } from "@/lib/utils"

function elapsed(ms: number) {
  const s = Math.max(0, Math.floor(ms / 1000))
  const h = Math.floor(s / 3600)
  return (h ? h + ":" : "") + pad2(Math.floor((s % 3600) / 60)) + ":" + pad2(s % 60)
}

export function RunPage() {
  const run = useApp((s) => s.run)
  const inRun = useApp((s) => s.inRun)
  const game = useApp((s) => s.game)
  const label = useApp(useShallow(translatorLabel))
  const [now, setNow] = useState(() => Date.now())

  useEffect(() => {
    if (!inRun) return
    const t = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(t)
  }, [inRun])

  const pct = run.fraction == null ? null : Math.floor(run.fraction * 100)
  const time = run.startedAt ? elapsed((inRun ? Math.max(now, run.startedAt) : run.finishedAt || now) - run.startedAt) : "00:00"
  const result = run.result
  // кадр проявлен ровно на долю готовности; готово — целиком
  const shown = result?.ok ? 1 : (run.fraction ?? 0)
  const stageNo = run.stage ? STAGES.findIndex(([id]) => id === run.stage) + 1 : 0

  return (
    <>
      <SceneHeader
        progress={shown}
        rebuildKey={run.title + (pct == null ? "" : "%")}
        dialog={
          <DialogBox
            who={<span className="text-signal">{stageNo ? `этап ${stageNo} из ${STAGES.length}` : "подготовка"}</span>}
            meta={`${label.node} · ${time}`}
          >
            <div className="text-[16px] leading-6 text-foreground">{result ? result.title : run.progTitle}</div>
            <div className="hud-num mt-0.5 truncate text-[13px] leading-6 text-dim">
              {result ? result.text : run.progMsg || (run.total ? `${num(run.done)} из ${num(run.total)} строк` : " ")}
            </div>
          </DialogBox>
        }
      >
        <div className="hud-label flex items-center gap-2 text-dim">
          <span className={cn("inline-block size-1.5 rounded-full", result ? (result.ok ? "bg-ok" : "bg-warn") : "bg-signal")} />
          <span className={cn("truncate", inRun && "status-shimmer")}>
            {inRun ? "Идёт русификация" : result ? result.title : "Русификация"}
            {game ? ` · ${game.name}` : ""}
          </span>
        </div>
        <h1 className="mt-3 text-[44px] leading-[48px] tracking-[-0.02em] text-foreground">
          {pct != null && !result ? (
            <>
              <span className="hud-num">{pct}%</span> <span className="text-iron">этапа</span>
            </>
          ) : (
            run.title
          )}
        </h1>
        <p className="mt-2 max-w-[560px] text-[16px] leading-6 text-pretty text-dim">
          {run.sub || (inRun ? "Можно свернуть окно — перевод продолжится" : "")}
        </p>
      </SceneHeader>

      <Wrap className="pt-9">
        <div className="grid grid-cols-[1fr_300px] rounded-lg shadow-[inset_0_0_0_1px_var(--hairline)]">
          <div className="flex min-w-0 flex-col">
            <div className="grid grid-cols-3">
              <Stat label="строк" value={run.total ? <>{num(run.done)} <span className="text-[16px] tracking-normal text-iron">/ {num(run.total)}</span></> : "—"} />
              <Stat label="прошло" value={time} />
              <Stat label={result ? "в проекте" : "ход этапа"} value={pct == null ? "—" : pct + "%"} />
            </div>
            <div className="mt-auto flex flex-col gap-3 border-t border-hairline p-5">
              <Meter fraction={run.fraction} />
              <div className="hud-num truncate text-[13px] text-dim" title={run.progMsg}>
                {result ? result.text : run.progMsg || run.progTitle}
              </div>
            </div>
          </div>
          <ol className="border-l border-hairline p-5">
            {STAGES.map(([id, title]) => {
              const st = run.stages[id]
              return (
                <li
                  key={id}
                  className={cn(
                    "relative grid h-9 grid-cols-[16px_1fr] items-center gap-3 text-[14px]",
                    "after:absolute after:top-[26px] after:left-[7.5px] after:h-[18px] after:border-l after:border-dotted after:border-iron last:after:hidden",
                    st === "active" ? "text-foreground" : st === "done" ? "text-dim" : st === "fail" ? "text-[#f2a5a8]" : "text-faint"
                  )}
                >
                  <span
                    className={cn(
                      "grid size-4 place-items-center rounded-full",
                      st === "done" && "bg-raised",
                      st === "active" && "shadow-[inset_0_0_0_1px_var(--signal)]",
                      st === "fail" && "shadow-[inset_0_0_0_1px_var(--destructive)]",
                      !st && "shadow-[inset_0_0_0_1px_var(--iron)]"
                    )}
                  >
                    {st === "done" && <CheckIcon className="size-2.5 text-foreground" weight="bold" />}
                    {st === "active" && <span className="size-1.5 rounded-full bg-signal" />}
                    {st === "fail" && <XCircleIcon className="size-3 text-destructive" />}
                  </span>
                  <span className="truncate">{title}</span>
                </li>
              )
            })}
          </ol>
        </div>

        {result && <ResultPanel />}

        <RunLog />
      </Wrap>

      <div className="flex-1" />
      {inRun && (
        <div className="sticky bottom-0 z-10 mt-10 -mb-10 flex h-16 items-center gap-4 border-t border-hairline bg-panel/95 px-6 backdrop-blur-md">
          <span className="min-w-0 flex-1 truncate text-[14px] text-dim">
            Прогресс сохраняется — при следующем запуске перевод продолжится с того же места.
          </span>
          <Button variant="outline" disabled={run.stopping} onClick={stopRun}>
            <StopIcon weight="fill" />
            {run.stopping ? "Останавливаю…" : "Остановить"}
          </Button>
        </div>
      )}
    </>
  )
}

function ResultPanel() {
  const result = useApp((s) => s.run.result)!
  const game = useApp((s) => s.game)
  const Icon = result.kind === "ok" ? CheckCircleIcon : result.kind === "warn" ? WarningIcon : XCircleIcon
  const gpuTrouble = result.kind !== "ok" && [result.text, ...result.msgs.map((m) => m.text)].some((t) => isGpuTrouble(t))
  return (
    <Panel title="Итог" state={result.kind === "ok" ? "done" : "warn"} className="mt-4">
      <div className="flex items-start gap-4">
        <Icon
          className={cn(
            "mt-0.5 size-8 shrink-0",
            result.kind === "ok" && "text-ok",
            result.kind === "warn" && "text-warn",
            result.kind === "err" && "text-destructive"
          )}
          weight="light"
        />
        <div className="min-w-0">
          <div className="text-[20px] leading-6">{result.title}</div>
          <div className="mt-1 text-[14px] text-pretty text-dim">{result.text}</div>
        </div>
      </div>
      {result.stats.length > 0 && (
        <div className="mt-5 grid rounded-lg border border-hairline" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(132px, 1fr))" }}>
          {result.stats.map(([t, v]) => (
            <Stat
              key={t}
              label={t}
              value={num(v)}
              tone={["Ошибки", "В ожидании", "Пропущено"].includes(t) && v ? "warn" : undefined}
            />
          ))}
        </div>
      )}
      {result.launchOptions && (
        <div className="mt-4 flex flex-wrap items-center gap-3 rounded-lg bg-white/[0.03] px-4 py-3">
          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-2 text-[14px]"><span className="size-1.5 rounded-full bg-warn" />Steam Deck: параметры запуска игры</div>
            <div className="mt-0.5 text-[12.5px] leading-[1.5] text-dim">
              Steam → свойства игры → «Общие» → «Параметры запуска». Без них Proton не загрузит модуль перевода.
            </div>
            <code className="selectable mt-1.5 block font-mono text-[12.5px] text-foreground">{result.launchOptions}</code>
          </div>
          <Button variant="outline" onClick={() => copyText(result.launchOptions, "Скопировано — вставьте в «Параметры запуска» игры")}>
            <CopyIcon />
            Скопировать
          </Button>
        </div>
      )}
      {result.msgs.length > 0 && (
        <div className="mt-4 flex flex-col gap-1.5">
          {result.msgs.map((m, i) => (
            <Msg key={i} kind={m.kind} icon={m.icon === "search" ? "search" : undefined}>
              {m.text}
            </Msg>
          ))}
        </div>
      )}
      <div className="mt-5 flex flex-wrap justify-end gap-2">
        {gpuTrouble && (
          <Button variant="outline" size="lg" className="mr-auto" onClick={openGpuHelp}>
            <LifebuoyIcon />
            Что делать, если нейросеть не запускается
          </Button>
        )}
        <Button variant="ghost" size="lg" onClick={() => game && api().open_folder(game.path)}>
          <FolderOpenIcon />
          Открыть папку игры
        </Button>
        {result.injected && (
          <Button variant="ghost" size="lg" onClick={() => restoreGame(game?.path, true)}>
            <ArrowCounterClockwiseIcon />
            Откатить
          </Button>
        )}
        {result.ok && (
          <Button variant="outline" size="lg" onClick={openExport}>
            <PackageIcon />
            Создать файл русификатора
          </Button>
        )}
        <Button size="lg" onClick={leaveResult}>
          Готово
        </Button>
      </div>
    </Panel>
  )
}

function RunLog() {
  const log = useApp((s) => s.run.log)
  const box = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const el = box.current
    if (el) el.scrollTop = el.scrollHeight
  }, [log.length])
  return (
    <Panel
      title="Журнал"
      className="mt-4"
      meta={
        <Button
          variant="ghost"
          size="xs"
          title="Готовый текст для сообщения об ошибке: версия, система, игра и журнал — без ключей и личных путей"
          onClick={copyReport}
        >
          <CopyIcon />
          Скопировать отчёт об ошибке
        </Button>
      }
      flush
    >
      <div ref={box} className="selectable max-h-[320px] min-h-[120px] overflow-y-auto px-5 py-4 font-mono text-[12px] leading-[1.75]">
        {log.length === 0 && <div className="text-faint">Журнал пуст</div>}
        {log.map((l) => (
          <div
            key={l.id}
            className={cn(
              "flex gap-3",
              l.cls === "s" && "text-foreground",
              l.cls === "w" && "text-warn",
              l.cls === "e" && "text-[#f2a5a8]",
              !l.cls && "text-dim"
            )}
          >
            <span className="shrink-0 text-iron">{l.t}</span>
            <span className={cn("shrink-0", l.cls === "s" ? "text-signal" : "text-transparent")}>›</span>
            <span className="min-w-0 break-words">{l.msg}</span>
          </div>
        ))}
      </div>
    </Panel>
  )
}
