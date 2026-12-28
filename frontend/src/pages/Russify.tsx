import { useMemo, useState } from "react"
import {
  ArrowCounterClockwiseIcon,
  ArrowsClockwiseIcon,
  CaretDownIcon,
  CheckIcon,
  CloudIcon,
  CpuIcon,
  DownloadSimpleIcon,
  EyeIcon,
  EyeSlashIcon,
  FolderIcon,
  FolderOpenIcon,
  GlobeIcon,
  InfoIcon,
  LightningIcon,
  MonitorIcon,
  PackageIcon,
  PauseIcon,
  TranslateIcon,
  WarningIcon,
} from "@phosphor-icons/react"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Checkbox } from "@/components/ui/checkbox"
import { Switch } from "@/components/ui/switch"
import { Label } from "@/components/ui/label"
import { InputGroup, InputGroupAddon, InputGroupButton, InputGroupInput } from "@/components/ui/input-group"
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover"
import { Command, CommandEmpty, CommandGroup, CommandInput, CommandItem, CommandList } from "@/components/ui/command"
import { Hint, Quality, TextLink, Tip } from "@/components/bits"
import { Meter, Msg, Panel, PathText, ProgressBox, Tag, Wrap } from "@/components/hud"
import { Cover } from "@/components/Cover"
import { SceneHeader, TranslatingDialog, type DialogLine } from "@/components/scene/Scene.tsx"
import { api } from "@/lib/api"
import { gbNum, samePath, size } from "@/lib/format"
import {
  HYMT_ID,
  MODEL_PICKS,
  applyProvider,
  chooseMachine,
  choosePreset,
  downloadHymt,
  downloadMachine,
  downloadPreset,
  importLocalModel,
  machineIsHymt,
  openExport,
  openGpuHelp,
  openPreview,
  pickGame,
  pickModel,
  providerOf,
  refreshModels,
  restoreGame,
  retryDownload,
  runInfo,
  saveCloud,
  selectMode,
  setCloud,
  setGpu,
  showPage,
  start,
  storeKey,
  testCloud,
  toggleManual,
  translatorLabel,
  useApp,
} from "@/lib/store"
import type { Mode } from "@/lib/types"
import { cn } from "@/lib/utils"
import { useShallow } from "zustand/react/shallow"

/* Пример реплик для окна диалога, пока для игры не сделан пробный перевод. */
const EXAMPLE: DialogLine[] = [
  { who: ["Mayor", "Староста"], en: "Take the lantern. The road to the old mill is dark tonight.", ru: "Возьми фонарь. Дорога к старой мельнице сегодня тёмная." },
  { who: ["Mayor", "Староста"], en: "Don't open the door to anyone after midnight.", ru: "Не открывай дверь никому после полуночи." },
  { who: ["You", "Вы"], en: "I remember this place. Something is wrong here.", ru: "Я помню это место. Здесь что-то не так." },
  { who: ["Kate", "Кейт"], en: "We should go back before the lantern burns out.", ru: "Нам стоит вернуться, пока фонарь не погас." },
]

const MODES: { id: Mode; title: string; desc: string; q: number; ql: string; icon: typeof CpuIcon }[] = [
  { id: "machine", title: "Машинный перевод", desc: "Быстро, офлайн, бесплатно. Любой ПК, даже без видеокарты.", q: 2, ql: "черновое качество", icon: TranslateIcon },
  { id: "local", title: "Нейросеть на ПК", desc: "Для мощных ПК. Офлайн, бесплатно, приватно.", q: 4, ql: "хорошее качество", icon: CpuIcon },
  { id: "cloud", title: "Облачная нейросеть", desc: "Любой ПК. Нужен API-ключ провайдера.", q: 5, ql: "отличное качество", icon: CloudIcon },
]

/* Hy-MT2 переводит заметно лучше OPUS-MT: у машинного способа с ним — «среднее качество». */
function modeQuality(id: Mode, hy: boolean): [number, string] {
  const m = MODES.find((x) => x.id === id)!
  return id === "machine" && hy ? [3, "среднее качество"] : [m.q, m.ql]
}

export function RussifyPage() {
  const game = useApp((s) => s.game)
  const label = useApp(useShallow(translatorLabel))
  const preview = useApp((s) => s.preview)

  // реплики из пробного перевода этой игры, иначе — пример
  const trial = useMemo(() => {
    const r = preview?.result
    if (!r || !game || preview.gameName !== game.name) return null
    const lines = r.pairs
      // только чистый текст: строки с разметкой игры ({i}, [имя], %d, <b>) в окне диалога читаются плохо
      .filter((p) => p.translation && !p.problem && p.source.length <= 140 && !/[{}[\]%<>\\]/.test(p.source) && p.source.trim() !== p.translation.trim())
      .slice(0, 12)
      .map((p) => ({ en: p.source, ru: p.translation! }))
    return lines.length ? { lines, translator: r.translator } : null
  }, [preview, game])

  return (
    <>
      <SceneHeader rebuildKey={game?.path || ""} dialog={
        <TranslatingDialog
          lines={trial ? trial.lines : EXAMPLE}
          meta={trial ? `пробный перевод · ${trial.translator}` : `пример · ${label.node}`}
        />
      }>
        <GameStatusLine />
        <h1 className="mt-3 text-[44px] leading-[48px] tracking-[-0.02em] text-balance text-foreground">
          Игра на русском <span className="text-iron">за три шага</span>
        </h1>
        <p className="mt-2 max-w-[560px] text-[16px] leading-6 text-pretty text-dim">
          Оригинальные файлы сохраняются, вернуть всё можно одной кнопкой
        </p>
      </SceneHeader>

      <Wrap className="flex flex-col gap-4 pt-4">
        <GameStep />
        <ModeStep />
      </Wrap>

      <div className="flex-1" />
      <RunBar />
    </>
  )
}

/* Строка над заголовком: какая игра выбрана и в каком она состоянии. */
function GameStatusLine() {
  const g = useApp((s) => s.game)
  let dot = "bg-iron"
  let text = "Игра не выбрана"
  if (g) {
    const pct = g.progress && g.progress.total && !g.russified ? Math.round((g.progress.done / g.progress.total) * 100) : 0
    dot = "bg-ok"
    text = `${g.name} · ${g.engine}`
    if (g.russified && (g.interrupted || g.intact === false)) {
      dot = "bg-warn"
      text += g.interrupted ? " · русификация не закончена" : " · перевод слетел"
    } else if (g.russified) text += " · уже на русском"
    else if (pct > 0 && pct < 100) {
      dot = "bg-warn"
      text += ` · переведено ${pct}% · можно продолжить`
    }
  }
  return (
    <div className="hud-label flex items-center gap-2 text-dim">
      <span className={cn("inline-block size-1.5 shrink-0 rounded-full", dot)} />
      <span className="truncate">{text}</span>
    </div>
  )
}

/* ---------------- 01: игра ---------------- */

function GameStep() {
  const game = useApp((s) => s.game)
  const entry = useApp((s) => (s.game ? s.lib.games.find((x) => samePath(x.path, s.game!.path)) : undefined))
  return (
    <Panel index="01" title="Игра" meta={game ? (entry?.sources?.length ? `найдена в библиотеке` : "папка выбрана вручную") : null} flush>
      {!game ? (
        <div className="grid grid-cols-[176px_1fr_auto] items-center gap-6 p-5">
          <div className="grid h-[84px] place-items-center rounded-[4px] border border-dashed border-iron text-faint">
            <FolderIcon className="size-5" />
          </div>
          <div className="min-w-0">
            <div className="text-[20px] leading-6">Выберите папку с игрой</div>
            <div className="mt-1 text-[14px] text-dim">Корень игры — там, где лежит её .exe. Движок определится сам.</div>
          </div>
          <div className="flex flex-col gap-2">
            <Button onClick={pickGame}>
              <FolderOpenIcon />
              Обзор…
            </Button>
            <Button variant="ghost" onClick={() => showPage("games")}>
              Мои игры
            </Button>
          </div>
        </div>
      ) : (
        <>
          <div className="grid grid-cols-[176px_1fr_auto] items-center gap-6 p-5">
            <div className="relative h-[84px] overflow-hidden rounded-[4px] outline outline-1 -outline-offset-1 outline-white/[0.08]">
              <Cover g={entry || { path: game.path, title: game.name, engine_title: game.engine }} />
            </div>
            <div className="min-w-0">
              <div className="truncate text-[20px] leading-6">{game.name}</div>
              <PathText className="mt-1">{game.path}</PathText>
              <div className="mt-3 flex flex-wrap gap-1.5">
                <Tag>{game.engine}</Tag>
                <GameStatusTags />
              </div>
            </div>
            <div className="flex flex-col gap-2">
              <Button variant="outline" onClick={pickGame}>
                <FolderOpenIcon />
                Сменить
              </Button>
              <Button variant="ghost" onClick={() => showPage("games")}>
                Мои игры
              </Button>
            </div>
          </div>
          {(game.notes || []).length > 0 && (
            <div className="flex flex-col gap-1.5 border-t border-hairline px-5 py-4">
              {(game.notes || []).map((n, i) => (
                <Msg key={i} kind="n">
                  {n}
                </Msg>
              ))}
            </div>
          )}
        </>
      )}
    </Panel>
  )
}

function GameStatusTags() {
  const g = useApp((s) => s.game)
  if (!g) return null
  const tags = []
  if (g.russified && g.interrupted)
    tags.push(
      <Tag key="i" tone="warn">
        <WarningIcon />
        Русификация не закончена
      </Tag>
    )
  else if (g.russified && g.intact === false)
    tags.push(
      <Tag key="b" tone="warn">
        <WarningIcon />
        Перевод слетел после обновления игры
      </Tag>
    )
  else if (g.russified)
    tags.push(
      <Tag key="r" tone="ok">
        <CheckIcon />
        Уже русифицирована
      </Tag>
    )
  if (g.progress && g.progress.total && !g.russified) {
    const pct = Math.round((g.progress.done / g.progress.total) * 100)
    if (pct > 0 && pct < 100)
      tags.push(
        <Tag key="p" tone="warn">
          <PauseIcon />
          Переведено {pct}% — можно продолжить
        </Tag>
      )
  }
  return <>{tags}</>
}

/* ---------------- 02: способ перевода ---------------- */

function ModeStep() {
  const mode = useApp((s) => s.mode)
  const hy = useApp(machineIsHymt)
  return (
    <Panel index="02" title="Способ перевода" meta="можно сменить в любой момент" flush>
      <div role="radiogroup" className="grid grid-cols-3 border-b border-hairline">
        {MODES.map((m) => {
          const on = m.id === mode
          const Icon = m.icon
          const [q, ql] = modeQuality(m.id, hy)
          return (
            <button
              key={m.id}
              role="radio"
              aria-checked={on}
              onClick={() => selectMode(m.id)}
              className={cn(
                "group relative flex flex-col p-5 text-left transition-colors duration-200 first:rounded-tl-lg last:rounded-tr-lg [&+&]:border-l [&+&]:border-hairline",
                on ? "bg-raised" : "hover:bg-white/[0.015]"
              )}
            >
              <span className={cn("absolute inset-x-0 top-0 h-px bg-signal transition-opacity duration-200", on ? "opacity-100" : "opacity-0")} />
              <span className="flex items-center justify-between text-dim">
                <Icon className={cn("size-4", on && "text-foreground")} />
                <Radio on={on} />
              </span>
              <span className="mt-3 text-[16px] leading-6 text-foreground">{m.title}</span>
              <span className="mt-1 text-[14px] leading-5 text-pretty text-dim">{m.desc}</span>
              <span className="mt-3">
                <Quality value={q} color={on ? "var(--foreground)" : "var(--dim)"} label={ql} />
              </span>
            </button>
          )
        })}
      </div>
      <div className="p-5">
        {mode === "machine" && <MachinePanel />}
        {mode === "local" && <LocalPanel />}
        {mode === "cloud" && <CloudPanel />}
      </div>
    </Panel>
  )
}

type MachineId = Parameters<typeof chooseMachine>[0]

function MachinePanel() {
  const machine = useApp((s) => s.init!.machine)
  const hy = machine.hymt
  const isHy = useApp(machineIsHymt)
  const downloads = useApp((s) => s.downloads)
  const busy = useApp((s) => s.busy)
  const useGpu = useApp((s) => s.useGpu)
  const box = useApp((s) => s.dl.machine)
  const fail = useApp((s) => s.localFail)
  const hyDl = !!downloads["local:" + HYMT_ID]
  const opusDl = !!downloads.machine
  const options = [
    {
      id: HYMT_ID as MachineId,
      title: "Hy-MT2 — нейросеть-переводчик",
      tag: "точнее, 33 языка",
      desc: "Переводит заметно грамотнее и понимает не только английский, но и японский, китайский, корейский и ещё 30 языков. Около секунды на строку даже без видеокарты, с видеокартой быстрее. От Tencent, работает офлайн.",
      installed: hy.installed,
      size: hy.partial ? `Продолжить · ${gbNum(hy.partial / 1e9)} из ${gbNum(hy.size_gb)} ГБ` : `${gbNum(hy.size_gb)} ГБ`,
      busy: hyDl,
      get: downloadHymt,
    },
    {
      id: "opus" as MachineId,
      title: "OPUS-MT — мгновенный",
      tag: "только английский",
      desc: "Доли секунды на фразу на любом процессоре. Переводит только с английского, качество черновое — подойдёт для очень слабого ПК или огромной игры.",
      installed: machine.installed,
      size: `${machine.download_mb} МБ`,
      busy: opusDl,
      get: downloadMachine,
    },
  ]
  return (
    <div className="flex flex-col gap-4">
      <div className="overflow-hidden rounded-lg border border-hairline">
        {options.map((o) => {
          const on = (o.id === HYMT_ID) === isHy
          return (
            <div
              key={o.id}
              role="radio"
              aria-checked={on}
              tabIndex={0}
              onClick={() => chooseMachine(o.id)}
              onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && chooseMachine(o.id)}
              className={cn(
                "flex cursor-default items-center gap-3 border-b border-hairline px-4 py-3 transition-colors last:border-b-0 focus-visible:outline-1 focus-visible:outline-ring",
                on ? "bg-raised" : "hover:bg-white/[0.02]"
              )}
            >
              <Radio on={on} />
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-2">
                  <span className={cn("text-[14px]", on ? "text-foreground" : "text-dim")}>{o.title}</span>
                  <Tag tone={o.id === HYMT_ID ? "signal" : undefined}>{o.tag}</Tag>
                </div>
                <div className="mt-0.5 text-[13px] leading-[1.5] text-pretty text-faint">{o.desc}</div>
              </div>
              <div className="flex shrink-0 flex-col items-end gap-1.5">
                {o.installed ? (
                  <Tag tone="ok">
                    <CheckIcon />
                    Скачан
                  </Tag>
                ) : (
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={o.busy || busy}
                    onClick={(e) => {
                      e.stopPropagation()
                      chooseMachine(o.id)
                      o.get()
                    }}
                  >
                    <DownloadSimpleIcon />
                    {o.size}
                  </Button>
                )}
              </div>
            </div>
          )
        })}
      </div>
      {isHy && (
        <div className="flex flex-wrap items-center gap-3">
          <Switch id="useGpuMt" checked={useGpu} onCheckedChange={setGpu} />
          <Label htmlFor="useGpuMt" className="text-[13px]">
            Использовать видеокарту
          </Label>
          <span className="text-[12.5px] text-faint">Hy-MT2 работает и на процессоре, видеокарта ускоряет его примерно вдвое.</span>
        </div>
      )}
      {box.visible && <ProgressBox fraction={box.fraction} text={box.text} notes={box.notes} />}
      {fail && fail.id === HYMT_ID && <FailBox />}
      <Hint>
        {isHy
          ? "Hy-MT2 — модель Tencent только для перевода (Apache 2.0), скачивается один раз (1,1 ГБ) и работает без интернета. Кнопки и меню переводятся по встроенному игровому словарю, термины игры — по её словарю. Для художественных диалогов с шутками и идиомами лучше нейросеть."
          : "OPUS-MT — модель Хельсинкского университета (en→ru) на процессоре, без видеокарты и интернета. Кнопки и меню переводятся по встроенному игровому словарю. Игры не на английском переводит Hy-MT2 — он скачается сам."}
      </Hint>
    </div>
  )
}

function hwText(s: ReturnType<typeof useApp.getState>) {
  const hw = s.hw
  if (!hw) return "Определяю железо…"
  const g = hw.gpus || []
  let text = `ОЗУ ${Math.round(hw.ram_gb)} ГБ`
  if (g.length) text += " · " + g.map((x) => `${x.name} (${Math.round(x.vram_gb)} ГБ)`).join(", ")
  else if (!hw.gpu_known) text += " · видеокарта определится после установки движка нейросети"
  else if (hw.gpu_error) text += " · видеокарту не удалось опросить (" + hw.gpu_error + ") — нейросеть будет работать на процессоре"
  else text += " · видеокарта не найдена — нейросеть будет работать на процессоре"
  return "Ваш ПК: " + text
}

function LocalPanel() {
  const hw = useApp(hwText)
  const presets = useApp((s) => s.init!.presets)
  const custom = useApp((s) => s.init!.settings.local_custom_model)
  const preset = useApp((s) => s.preset)
  const rec = useApp((s) => s.hw?.recommended)
  const downloads = useApp((s) => s.downloads)
  const busy = useApp((s) => s.busy)
  const useGpu = useApp((s) => s.useGpu)
  const box = useApp((s) => s.dl.local)
  const fail = useApp((s) => s.localFail)
  const gpuMissing = useApp((s) => !!s.hw && !!s.hw.gpu_known && !(s.hw.gpus || []).length)

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 font-mono text-[11.5px] text-dim">
        <span className="flex items-center gap-2">
          <MonitorIcon className="size-4 text-faint" />
          {hw}
        </span>
        {gpuMissing && (
          <TextLink className="font-sans text-[12px]" onClick={openGpuHelp}>
            Видеокарта есть, но её не видно?
          </TextLink>
        )}
      </div>
      <div className="overflow-hidden rounded-lg border border-hairline">
        {custom ? (
          <div className="flex items-center gap-3 bg-raised px-3.5 py-3">
            <Radio on />
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-2 text-[13.5px] font-medium">
                Своя модель <Tag>GGUF</Tag>
              </div>
              <PathText>{custom}</PathText>
            </div>
            <span className="text-[12px] text-faint">изменить — в настройках</span>
          </div>
        ) : (
          presets.map((p) => {
            const on = preset === p.id
            const dl = !!downloads["local:" + p.id]
            return (
              <div
                key={p.id}
                role="radio"
                aria-checked={on}
                tabIndex={0}
                onClick={() => choosePreset(p.id)}
                onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && choosePreset(p.id)}
                className={cn(
                  "flex cursor-default items-center gap-3 border-b border-hairline px-4 py-3 transition-colors last:border-b-0 focus-visible:outline-1 focus-visible:outline-ring",
                  on ? "bg-raised" : "hover:bg-white/[0.02]"
                )}
              >
                <Radio on={on} />
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className={cn("text-[14px]", on ? "text-foreground" : "text-dim")}>{p.title}</span>
                    {rec === p.id && <Tag tone="signal">рекомендуется для вашего ПК</Tag>}
                  </div>
                  <div className="mt-0.5 text-[13px] text-pretty text-faint">{p.description}</div>
                </div>
                <div className="flex shrink-0 flex-col items-end gap-1.5">
                  {p.installed ? (
                    <Tag tone="ok">
                      <CheckIcon />
                      Скачана
                    </Tag>
                  ) : (
                    <Button
                      variant="outline"
                      size="sm"
                      disabled={dl || busy}
                      onClick={(e) => {
                        e.stopPropagation()
                        downloadPreset(p.id)
                      }}
                    >
                      <DownloadSimpleIcon />
                      {p.partial ? `Продолжить · ${gbNum(p.partial / 1e9)} из ${gbNum(p.size_gb)} ГБ` : `${gbNum(p.size_gb)} ГБ`}
                    </Button>
                  )}
                  <span className="hud-num text-[11px] text-faint">от {p.min_ram_gb} ГБ ОЗУ</span>
                </div>
              </div>
            )
          })
        )}
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <Switch id="useGpu" checked={useGpu} onCheckedChange={setGpu} />
        <Label htmlFor="useGpu" className="text-[13px]">
          Использовать видеокарту
        </Label>
        <span className="text-[12.5px] text-faint">Ускоряет перевод в разы (NVIDIA, AMD, Intel — через Vulkan).</span>
      </div>
      {box.visible && <ProgressBox fraction={box.fraction} text={box.text} notes={box.notes} />}
      {fail && fail.id !== HYMT_ID && <FailBox />}
      <Hint>
        Модели Gemma 4 от Google (Apache 2.0) скачиваются один раз и работают полностью офлайн. Первый запуск на CPU может быть
        неспешным — это нормально. Уже скачали файл модели (.gguf) сами?{" "}
        <TextLink onClick={() => importLocalModel(useApp.getState().preset || useApp.getState().hw?.recommended)}>
          Указать файл
        </TextLink>
      </Hint>
    </div>
  )
}

function Radio({ on }: { on?: boolean }) {
  return (
    <span
      className={cn(
        "size-4 shrink-0 rounded-full transition-shadow duration-200",
        on ? "shadow-[inset_0_0_0_5px_var(--foreground)]" : "shadow-[inset_0_0_0_1px_var(--iron)]"
      )}
    />
  )
}

/* Модель не скачалась: причина, сколько уже скачано, и все пути дальше. */
function FailBox() {
  const f = useApp((s) => s.localFail)!
  const kept =
    f.partial && !/сохранено/.test(f.error)
      ? `Скачано ${size(f.partial)} из ${gbNum(f.sizeGb, 2)} ГБ — при повторе загрузка продолжится с этого места.`
      : ""
  const hosts = f.urls.map((u) => {
    try {
      return new URL(u).host.replace(/^www\./, "")
    } catch {
      return u
    }
  })
  return (
    <div className="flex flex-col gap-2.5">
      <Msg kind={f.cancelled ? "w" : "e"}>
        <div className="font-medium">{f.cancelled ? "Загрузка остановлена" : `${f.title} не скачалась`}</div>
        {!f.cancelled && <div>{f.error}</div>}
        {kept && <div className="text-faint">{kept}</div>}
      </Msg>
      <div className="flex flex-wrap gap-2">
        <Button size="sm" onClick={() => retryDownload(f.id)}>
          <DownloadSimpleIcon />
          {f.partial ? "Продолжить загрузку" : "Скачать ещё раз"}
        </Button>
        {f.urls.length > 0 && (
          <Button size="sm" variant="outline" onClick={toggleManual}>
            <GlobeIcon />
            Скачать вручную
          </Button>
        )}
        <Button size="sm" variant="outline" onClick={() => importLocalModel(f.id)}>
          <FolderOpenIcon />
          Указать скачанный файл
        </Button>
        {f.log && (
          <Button size="sm" variant="ghost" onClick={() => api().open_download_log()}>
            <InfoIcon />
            Журнал загрузки
          </Button>
        )}
      </div>
      {f.manualOpen && (
        <div className="flex flex-col gap-1.5 rounded-lg border border-hairline p-3 text-[13px] text-dim">
          <span>Скачайте файл браузером по любой ссылке (это один и тот же файл), затем нажмите «Указать скачанный файл»:</span>
          {f.urls.map((u, i) => (
            <TextLink key={u} className="self-start font-mono text-[12px]" onClick={() => api().open_url(u)}>
              {hosts[i]}
              {i ? " (зеркало)" : ""}
            </TextLink>
          ))}
          {f.log && <span className="text-[12px] text-faint">Если пишете автору — приложите журнал: {f.log}</span>}
        </div>
      )}
    </div>
  )
}

function CloudPanel() {
  const providers = useApp((s) => s.init!.providers)
  const saved = useApp((s) => s.init!.saved_keys)
  const providerId = useApp((s) => s.provider)
  const p = useApp(providerOf)
  const cloud = useApp((s) => s.cloud)
  const [showKey, setShowKey] = useState(false)
  const [listOpen, setListOpen] = useState(false)

  return (
    <div className="flex flex-col gap-5">
      <div className="flex flex-wrap gap-1.5">
        {providers.map((x) => {
          const on = x.id === providerId
          return (
            <button
              key={x.id}
              onClick={() => applyProvider(x.id)}
              className={cn(
                "inline-flex h-8 items-center gap-2 rounded-lg border px-3 text-[13px] transition-colors",
                on ? "border-dim bg-raised text-foreground" : "border-hairline text-dim hover:border-iron hover:text-foreground"
              )}
            >
              {x.title}
              {saved[x.id] && (
                <Tip text="Ключ сохранён на этом ПК">
                  <span className="size-1.5 rounded-full bg-ok" />
                </Tip>
              )}
            </button>
          )
        })}
      </div>

      <div className="grid gap-x-5 gap-y-4 md:grid-cols-2">
        <div className="flex flex-col gap-1.5">
          <Label className="hud-label" htmlFor="cloudUrl">
            Адрес API
          </Label>
          <Input
            id="cloudUrl"
            className="h-9 font-mono text-[12.5px]"
            value={cloud.url}
            placeholder="https://…/v1"
            spellCheck={false}
            onChange={(e) => setCloud({ url: e.target.value })}
            onBlur={saveCloud}
          />
        </div>
        <div className="flex flex-col gap-1.5">
          <div className="flex items-center justify-between">
            <Label className="hud-label" htmlFor="cloudKey">
              {p?.key_label || "API-ключ"}
            </Label>
            {p?.key_url && (
              <TextLink className="text-[12px]" onClick={() => api().open_url(p.key_url)}>
                {p.needs_key ? "где взять ключ" : "сайт"}
              </TextLink>
            )}
          </div>
          <InputGroup className="h-9">
            <InputGroupInput
              id="cloudKey"
              className="font-mono text-[12.5px]"
              type={showKey ? "text" : "password"}
              value={cloud.key}
              autoComplete="off"
              spellCheck={false}
              placeholder={saved[providerId] ? "ключ сохранён · введите новый, чтобы заменить" : p?.needs_key ? "вставьте ключ" : "не нужен"}
              onChange={(e) => setCloud({ key: e.target.value })}
              onBlur={storeKey}
            />
            <InputGroupAddon align="inline-end">
              <InputGroupButton size="icon-xs" aria-label="Показать ключ" onClick={() => setShowKey((v) => !v)}>
                {showKey ? <EyeSlashIcon /> : <EyeIcon />}
              </InputGroupButton>
            </InputGroupAddon>
          </InputGroup>
          <label className="mt-1 flex items-center gap-2 text-[12.5px] text-dim">
            <Checkbox
              checked={cloud.remember}
              onCheckedChange={(v) => {
                setCloud({ remember: !!v })
                storeKey()
              }}
            />
            Запомнить ключ на этом ПК (хранится зашифрованным)
          </label>
        </div>

        <div className="flex flex-col gap-1.5 md:col-span-2">
          <Label className="hud-label" htmlFor="cloudModel">
            Модель
          </Label>
          <div className="flex gap-1.5">
            <Input
              id="cloudModel"
              className="h-9 font-mono text-[12.5px]"
              value={cloud.model}
              placeholder="имя модели"
              spellCheck={false}
              onChange={(e) => setCloud({ model: e.target.value })}
              onBlur={saveCloud}
            />
            <Popover open={listOpen} onOpenChange={setListOpen}>
              <Tip text={cloud.models.length ? "Все модели провайдера" : "Сначала загрузите список кнопкой справа"}>
                <PopoverTrigger asChild>
                  <Button variant="outline" size="icon-lg" disabled={!cloud.models.length} aria-label="Список моделей">
                    <CaretDownIcon />
                  </Button>
                </PopoverTrigger>
              </Tip>
              <PopoverContent align="end" className="w-[360px] p-0">
                <Command>
                  <CommandInput placeholder="Найти модель" />
                  <CommandList className="max-h-[280px]">
                    <CommandEmpty>Такой модели нет</CommandEmpty>
                    <CommandGroup>
                      {cloud.models.map((m) => (
                        <CommandItem
                          key={m}
                          value={m}
                          className="font-mono text-[12px]"
                          onSelect={() => {
                            pickModel(m)
                            setListOpen(false)
                          }}
                        >
                          {m}
                          {m === cloud.model && <CheckIcon className="ml-auto text-signal" />}
                        </CommandItem>
                      ))}
                    </CommandGroup>
                  </CommandList>
                </Command>
              </PopoverContent>
            </Popover>
            <Tip text="Загрузить список моделей у провайдера">
              <Button variant="outline" size="icon-lg" onClick={refreshModels} aria-label="Загрузить список моделей">
                <ArrowsClockwiseIcon className={cn(cloud.refreshing && "animate-spin")} />
              </Button>
            </Tip>
          </div>
          {cloud.models.length > 0 && (
            <div className="mt-1 flex flex-wrap gap-1.5">
              {cloud.models.slice(0, MODEL_PICKS).map((m) => (
                <button
                  key={m}
                  onClick={() => pickModel(m)}
                  className={cn(
                    "h-7 rounded-md border px-2.5 font-mono text-[12px] transition-colors",
                    m === cloud.model.trim()
                      ? "border-dim bg-raised text-foreground"
                      : "border-hairline text-dim hover:border-iron hover:text-foreground"
                  )}
                >
                  {m}
                </button>
              ))}
            </div>
          )}
          <span className="text-[12px] text-faint">{cloud.hint}</span>
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-3">
        <Button variant="outline" onClick={testCloud} disabled={cloud.test.state === "busy"}>
          <LightningIcon />
          Проверить подключение
        </Button>
        {cloud.test.text && (
          <span
            className={cn(
              "selectable text-[12.5px]",
              cloud.test.state === "ok" && "text-ok",
              cloud.test.state === "err" && "text-[#f2a5a8]",
              cloud.test.state === "busy" && "text-faint"
            )}
          >
            {cloud.test.text}
          </span>
        )}
      </div>
      {p?.note && <Hint>{p.note}</Hint>}
    </div>
  )
}

/* ---------------- 03: запуск ---------------- */

function RunBar() {
  const info = useApp(useShallow(runInfo))
  const game = useApp((s) => s.game)
  const busy = useApp((s) => s.busy)
  return (
    <div className="sticky bottom-0 z-10 mt-10 -mb-10 border-t border-hairline bg-panel/95 backdrop-blur-md">
      {busy && <Meter fraction={null} className="absolute inset-x-0 top-0 rounded-none" />}
      <div className="flex h-16 items-center gap-2 px-6">
        <div className="flex min-w-0 flex-1 items-center gap-3 whitespace-nowrap">
          <span className="hud-label shrink-0 text-iron @max-[1040px]/main:hidden">03 · запуск</span>
          <span className="truncate text-[14px] text-dim" title={info.hint}>
            {info.hint}
          </span>
        </div>
        <Tip text="Вернуть игре оригинальные файлы">
          <Button variant="ghost" disabled={!info.canRestore} onClick={() => restoreGame(game?.path)}>
            <ArrowCounterClockwiseIcon />
            <span className="@max-[1040px]/main:hidden">Откатить</span>
          </Button>
        </Tip>
        <Tip text={info.exportTitle}>
          <Button variant="ghost" disabled={!info.canExport} onClick={openExport}>
            <PackageIcon />
            <span className="@max-[1040px]/main:hidden">Файл русификатора</span>
          </Button>
        </Tip>
        <Tip text="Перевести 20 строк из разных мест игры — оценить качество до полного перевода">
          <Button variant="outline" disabled={!info.canPreview} onClick={() => openPreview(0)}>
            <EyeIcon />
            Пробный перевод
          </Button>
        </Tip>
        <Button disabled={!info.can} onClick={start}>
          Русифицировать
        </Button>
      </div>
    </div>
  )
}
