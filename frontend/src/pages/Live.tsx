import { useMemo } from "react"
import {
  ArrowsClockwiseIcon,
  CheckIcon,
  DownloadSimpleIcon,
  EyeIcon,
  EyeSlashIcon,
  LifebuoyIcon,
  LightningIcon,
  PowerIcon,
  StopIcon,
  WarningIcon,
  XIcon,
  BroadcastIcon,
} from "@phosphor-icons/react"

import { Button } from "@/components/ui/button"
import { Switch } from "@/components/ui/switch"
import { Slider } from "@/components/ui/slider"
import { Kbd, KbdGroup } from "@/components/ui/kbd"
import { Hint } from "@/components/bits"
import { Panel, PathText, SettingRow, Wrap } from "@/components/hud"
import { SceneHeader, TranslatingDialog } from "@/components/scene/Scene.tsx"
import { fmtMs } from "@/lib/format"
import {
  installOcr,
  liveCmd,
  removeLiveListItem,
  retryOcr,
  setLiveAutostart,
  setLiveDeep,
  setLiveMode,
  setLiveRange,
  toggleLive,
  isGpuTrouble,
  openGpuHelp,
  useApp,
} from "@/lib/store"
import type { OverlayStatus } from "@/lib/types"
import { cn } from "@/lib/utils"

const SAMPLE: [string, string][] = [
  ["Rest at the bench?", "Отдохнуть на скамейке?"],
  ["Geo collected", "Собрано гео"],
  ["Press any key", "Нажмите любую клавишу"],
  ["Quest complete", "Задание выполнено"],
  ["Save and quit", "Сохранить и выйти"],
]

const MODES: [string, string][] = [
  ["auto", "Как в «Русификации»"],
  ["machine", "Машинный"],
  ["cloud", "Облачная нейросеть"],
  ["local", "Нейросеть на ПК"],
]

const MODE_HINT: Record<string, string> = {
  auto: "Тот же способ, что выбран на вкладке «Русификация». Если он недоступен — машинный.",
  machine: "Самый быстрый (доли секунды на фразу), офлайн и не занимает видеокарту — лучший выбор для экшена и онлайн-игр.",
  cloud: "Переводит лучше машинного; скорость зависит от сервиса и интернета. Нужен ключ на вкладке «Русификация».",
  local:
    "Качественнее машинного и офлайн, но медленнее: на слабом ПК новая фраза переводится секунды. Перевод всё равно появляется один раз и не подменяется.",
}

const cut = (s: string, n = 28) => (s.length > n ? s.slice(0, n - 1) + "…" : s)

function heroText(st: OverlayStatus, switching: string | null) {
  const on = !!st.running
  let title = "Выключен"
  let sub = "Включите один раз — дальше перевод сам появляется в играх, пока работает значок в трее."
  if (switching) return { title: switching === "on" ? "Запускаю…" : "Выключаю…", sub }
  if (!st.windows) {
    title = "Только для Windows"
    sub = "Живой перевод использует распознавание текста Windows."
  } else if (on && st.paused) {
    title = "Перевод скрыт"
    sub = "Нажмите Alt+T в игре или «Показать перевод»."
  } else if (on && st.ocr && st.ocr.starting) {
    title = "Запускается…"
    sub = "Готовлю распознавание текста."
  } else if (on && st.ocr && !st.ocr.ok && st.ocr.code) {
    title = "Не хватает распознавания текста"
    sub = "Без него перевод не появится — см. ниже."
  } else if (on && st.game) {
    title = "Переводит"
    sub = "Перевод появляется поверх игры, как только текст перестаёт печататься."
  } else if (on) {
    title = "Включён — ждёт игру"
    sub = "Запустите игру: как только она на экране, перевод появится поверх неё."
  }
  if (on && st.translator && st.translator.error) sub = "Переводчик: " + st.translator.error
  return { title, sub }
}

export function LivePage() {
  const st = useApp((s) => s.liveSt) || {}
  const switching = useApp((s) => s.liveSwitching)
  const on = !!st.running
  const { title, sub } = heroText(st, switching)
  const recent = (st.recent || []).slice(0, 6)
  // настоящие фразы с экрана, пока оверлей ничего не перевёл — пример
  const real = on ? recent.filter((r) => r.src && r.tr && r.src.length <= 140) : []
  // новые фразы приходят каждой проверкой статуса — окно перезапускаем, только когда они правда другие
  const realKey = JSON.stringify(real.map((r) => [r.src, r.tr]))
  const lines = useMemo(() => {
    const pairs: [string, string][] = JSON.parse(realKey)
    return (pairs.length ? pairs : SAMPLE).map(([en, ru]) => ({ en, ru }))
  }, [realKey])
  const g = on ? st.game || st.last_game : null

  return (
    <>
      <SceneHeader
        className="h-[420px]"
        rebuildKey={title + sub}
        dialog={<TranslatingDialog lines={lines} meta={real.length ? `с экрана${g ? " · " + cut(g.title, 24) : ""}` : "пример"} />}
      >
        <div className="hud-label flex items-center gap-2 text-dim">
          <span className={cn("inline-block size-1.5 rounded-full", on ? "animate-[live-blink_2.4s_ease-in-out_infinite] bg-live" : "bg-iron")} />
          {title}
          {on && !!st.count && <span className="text-iron">· переведено фраз: {st.count}</span>}
        </div>
        <h1 className="mt-3 text-[44px] leading-[48px] tracking-[-0.02em] text-foreground">
          Живой перевод <span className="text-iron">поверх игры</span>
        </h1>
        <p className="mt-2 max-w-[560px] text-[16px] leading-6 text-pretty text-dim">{sub}</p>
        <div className="mt-4 flex flex-wrap gap-2">
          <Button variant={on ? "outline" : "default"} onClick={toggleLive} disabled={!!switching}>
            <PowerIcon />
            {on ? "Выключить" : "Включить"}
          </Button>
          {on && isGpuTrouble(st.translator?.error) && (
            <Button variant="outline" onClick={openGpuHelp}>
              <LifebuoyIcon />
              Что делать?
            </Button>
          )}
        </div>
      </SceneHeader>

      <Wrap className="pb-6">
      <p className="mt-6 max-w-[78ch] text-[14px] leading-[1.6] text-pretty text-dim">
        Программа распознаёт всё, что написано на экране, — интерфейс, диалоги, надписи на картинках и текстурах, пиксельные
        и особые шрифты — и показывает перевод прямо поверх оригинала. Файлы игры не меняются — подходит для Game Pass,
        лицензий, Unreal, Godot и любых других игр. В играх, русифицированных файлами, дополняет перевод: русский текст не
        трогает, переводит то, что осталось на английском.
      </p>

      <div className="mt-4 flex flex-col gap-4">
        {g && <NowPanel />}
        {on && st.hint && (
          <Notice tone="warn" title={st.hint_title || "Подсказка"} text={st.hint} />
        )}
        {on && st.candidate && (
          <Notice
            tone="info"
            title={`Окно «${st.candidate.title}»`}
            text="Окно не на весь экран и его нет в «Моих играх», поэтому оно не переводится. Если это игра — включите перевод для неё."
          >
            <Button size="sm" variant="outline" onClick={() => liveCmd("mark?list=always&what=candidate")}>
              <CheckIcon />
              Переводить это окно
            </Button>
          </Notice>
        )}
        <OcrNotice />

        <div className="grid grid-cols-2 gap-4">
          <ModePanel />
          <LookPanel />
        </div>

        <Panel flush>
          <SettingRow
            title="Надписи на картинках и текстурах"
            desc="Когда экран замирает (меню, табличка, диалог ждёт клика), кадр распознаётся ещё раз подробнее — в полном разрешении или в нескольких вариантах. Так находятся надписи на картинках, текстурах, кнопках-картинках, мелкий, пиксельный и стилизованный текст. На слабом ПК можно выключить."
          >
            <Switch checked={st.settings?.live_deep !== false} onCheckedChange={setLiveDeep} />
          </SettingRow>
          <SettingRow
            title="Запускать вместе с Windows"
            desc="Живой перевод будет ждать игры в трее (значок у часов) сразу после входа в Windows."
          >
            <Switch checked={!!st.autostart} onCheckedChange={setLiveAutostart} />
          </SettingRow>
        </Panel>

        <KeysPanel />
        <WindowsPanel />
        <FeedPanel />

        <Panel title="Чтобы всё работало">
          <ul className="flex flex-col gap-2.5 text-[12.5px] leading-[1.6] text-dim">
            <li className="flex gap-3">
              <span className="hud-num text-faint">1</span>
              Игра — в оконном режиме или «Окно без рамки» (Borderless): поверх эксклюзивного полноэкранного режима Windows ничего
              не рисует.
            </li>
            <li className="flex gap-3">
              <span className="hud-num text-faint">2</span>
              Для игр на Unity, Ren'Py и RPG Maker лучше всего вместе: «Русификация» файлами переводит интерфейс и диалоги прямо в
              игре, с её шрифтами и без задержки, а живой перевод дополняет её — надписи на картинках и текстурах. Русский текст
              он не трогает.
            </li>
            <li className="flex gap-3">
              <span className="hud-num text-faint">3</span>
              Машинный перевод — самый быстрый и не нагружает видеокарту. Нейросеть переводит лучше, но с задержкой в 1–3 секунды.
            </li>
          </ul>
        </Panel>
      </div>
      </Wrap>
    </>
  )
}

function Notice({
  tone,
  title,
  text,
  children,
}: {
  tone: "warn" | "info"
  title: string
  text: string
  children?: React.ReactNode
}) {
  return (
    <div
      className={cn(
        "flex items-start gap-4 rounded-lg px-4 py-3.5 shadow-[inset_0_0_0_1px_var(--hairline)]",
        tone === "warn" ? "bg-warn/[0.04]" : "bg-white/[0.02]"
      )}
    >
      {tone === "warn" ? (
        <WarningIcon className="mt-0.5 size-5 shrink-0 text-warn" />
      ) : (
        <BroadcastIcon className="mt-0.5 size-5 shrink-0 text-live" />
      )}
      <div className="min-w-0 flex-1">
        <div className="text-[14px]">{title}</div>
        <div className="mt-0.5 text-[13px] leading-[1.55] text-pretty text-dim">{text}</div>
      </div>
      {children && <div className="flex shrink-0 flex-col gap-1.5">{children}</div>}
    </div>
  )
}

function NowPanel() {
  const st = useApp((s) => s.liveSt)!
  const g = (st.game || st.last_game)!
  const info: string[] = []
  if (st.capture === "window") info.push("кадр снимается с окна игры")
  else if (st.capture === "screen")
    info.push("кадр снимается с экрана" + (st.capture_excluded ? " (перевод в него не попадает)" : ""))
  if (st.ocr && st.ocr.name === "paddle") info.push(`распознавание — нейросеть (${st.ocr.device || "процессор"})`)
  else
    info.push(
      st.verify_ru ? "русский текст не трогается (проверка русским распознаванием Windows)" : "русский текст узнаётся по приметам"
    )
  const sp = st.speed || {}
  const speed: [string, number | undefined][] = [
    ["распознавание", sp.ocr_ms],
    ["перевод фразы", sp.translate_ms],
    ["на экране через", sp.shown_ms],
  ]
  return (
    <Panel

      title={st.game ? "Сейчас" : "Последняя игра"}
      state={st.game ? "done" : "todo"}
      meta={st.deep && st.deep.on ? <span>надписей на картинках: {st.deep.found || 0}</span> : null}
    >
      <div className="flex items-start gap-5">
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2.5 text-[17px] font-medium">
            <span className={cn("inline-block size-2", st.game ? "animate-[live-blink_2.4s_ease-in-out_infinite] bg-live" : "bg-white/25")} />
            {g.title}
          </div>
          <div className="mt-1 text-[12.5px] text-faint">
            {(g.reason || "") + (g.region ? " · выбрана область текста (Alt+R — выбрать заново)" : "")}
          </div>
          <div className="mt-2 text-[12px] text-faint">{info.join(" · ")}</div>
        </div>
        <div className="grid shrink-0 grid-cols-3 rounded-lg border border-hairline">
          {speed.map(([t, v]) => (
            <div key={t} className="flex flex-col gap-1 border-l border-hairline px-3 py-2 first:border-l-0">
              <span className="hud-label text-[10px]">{t}</span>
              <span className="hud-num text-[15px] text-foreground">{v ? "~" + fmtMs(v) : "—"}</span>
            </div>
          ))}
        </div>
      </div>
      <div className="mt-4 flex flex-wrap gap-2">
        <Button size="sm" variant="outline" onClick={() => liveCmd("toggle")}>
          {st.paused ? <EyeIcon /> : <EyeSlashIcon />}
          {st.paused ? "Показать перевод" : "Скрыть перевод"}
        </Button>
        <Button size="sm" variant="outline" onClick={() => liveCmd("now")}>
          <LightningIcon />
          Перевести сейчас
        </Button>
        {!!g.region && (
          <Button size="sm" variant="ghost" onClick={() => liveCmd("region_clear")}>
            <XIcon />
            Сбросить область
          </Button>
        )}
        <Button size="sm" variant="ghost" onClick={() => liveCmd("mark?list=never")}>
          <StopIcon />
          Не переводить эту игру
        </Button>
      </div>
    </Panel>
  )
}

function OcrNotice() {
  const st = useApp((s) => s.liveSt) || {}
  const restarting = useApp((s) => s.ocrRestarting)
  const ocr = st.ocr || {}
  const need = st.running && !ocr.ok && !ocr.starting && ocr.code
  if (!need) return null
  const noLang = ocr.code === "no_language"
  return (
    <Notice
      tone="warn"
      title={noLang ? "Нужно распознавание английского текста" : "Распознавание текста не запустилось"}
      text={
        restarting
          ? "Перезапускаю живой перевод…"
          : noLang
            ? "Это бесплатный компонент Windows. Установка займёт минуту (нужны права администратора), потом нажмите «Проверить снова»."
            : ocr.error || "Подробности — в журнале live.log в папке данных программы."
      }
    >
      {noLang && (
        <Button size="sm" onClick={installOcr}>
          <DownloadSimpleIcon />
          Установить
        </Button>
      )}
      <Button size="sm" variant="ghost" onClick={retryOcr}>
        <ArrowsClockwiseIcon />
        Проверить снова
      </Button>
    </Notice>
  )
}

function ModePanel() {
  const st = useApp((s) => s.liveSt) || {}
  const mode = st.settings?.live_mode || "auto"
  const tr = (st.speed || {}).translate_ms
  const measured =
    tr && st.translator && st.translator.mode === (mode === "auto" ? st.translator.mode : mode)
      ? ` Сейчас на этом ПК одна новая фраза переводится за ~${fmtMs(tr)}.`
      : ""
  return (
    <Panel title="Способ перевода" state="done">
      <div className="grid grid-cols-2 gap-px rounded-lg border border-hairline bg-hairline">
        {MODES.map(([id, title]) => (
          <button
            key={id}
            onClick={() => setLiveMode(id)}
            className={cn(
              "relative h-10 bg-[#09090b] px-3 text-left text-[12.5px] transition-colors",
              mode === id ? "bg-raised text-foreground" : "text-dim hover:bg-white/[0.03] hover:text-foreground"
            )}
          >
            {mode === id && <span className="absolute top-0 bottom-0 left-0 w-[2px] bg-signal" />}
            {title}
          </button>
        ))}
      </div>
      <Hint className="mt-3">{(MODE_HINT[mode] || "") + measured}</Hint>
    </Panel>
  )
}

function LookPanel() {
  const cfg = useApp((s) => s.liveSt?.settings) || {}
  const scale = cfg.live_font_scale || 1
  const op = cfg.live_opacity || 0.86
  return (
    <Panel title="Вид перевода" state="done">
      <div className="flex flex-col gap-4">
        <div className="flex flex-col gap-2.5">
          <div className="flex items-center justify-between text-[12.5px] text-dim">
            Размер текста <span className="hud-num text-foreground">{Math.round(scale * 100)}%</span>
          </div>
          <Slider min={70} max={160} step={5} value={[Math.round(scale * 100)]} onValueChange={(v) => setLiveRange("live_font_scale", v[0] / 100)} />
        </div>
        <div className="flex flex-col gap-2.5">
          <div className="flex items-center justify-between text-[12.5px] text-dim">
            Непрозрачность плашки <span className="hud-num text-foreground">{Math.round(op * 100)}%</span>
          </div>
          <Slider min={50} max={100} step={2} value={[Math.round(op * 100)]} onValueChange={(v) => setLiveRange("live_opacity", v[0] / 100)} />
        </div>
        {/* плашка как в игре — поверх «кадра» */}
        <div className="relative grid h-[88px] place-items-center overflow-hidden rounded-lg border border-hairline bg-[repeating-linear-gradient(135deg,#101014_0_10px,#0c0c0f_10px_20px)] px-4">
          <div
            className="max-w-full px-3 py-1.5 text-center text-white"
            style={{ fontSize: (15 * scale).toFixed(1) + "px", background: `rgba(14,16,24,${op})` }}
          >
            Добро пожаловать, путник. Деревня давно ждёт тебя.
          </div>
        </div>
      </div>
    </Panel>
  )
}

function KeysPanel() {
  const st = useApp((s) => s.liveSt) || {}
  const busy = st.running ? st.busy_hotkeys || [] : []
  const names: Record<string, string> = { toggle: "Alt+T", now: "Alt+Y", region: "Alt+R" }
  const rows: [string, string][] = [
    ["T", "показать или скрыть перевод"],
    ["Y", "перевести сейчас, не дожидаясь, пока текст допечатается"],
    ["R", "обвести мышью область с текстом (например, только окно диалогов) — запомнится для этой игры"],
  ]
  return (
    <Panel title="Горячие клавиши" state="done">
      <div className="flex flex-col gap-2">
        {rows.map(([k, t]) => (
          <div key={k} className="flex items-center gap-4">
            <KbdGroup className="w-[86px] shrink-0">
              <Kbd className="border border-white/10 bg-raised font-mono text-foreground">Alt</Kbd>
              <span className="text-faint">+</span>
              <Kbd className="border border-white/10 bg-raised font-mono text-foreground">{k}</Kbd>
            </KbdGroup>
            <span className="text-[12.5px] text-dim">{t}</span>
          </div>
        ))}
      </div>
      <Hint className="mt-4">
        Клавиши работают только пока на экране игра — в остальных программах сочетания не перехватываются. В играх,
        русифицированных программой, Alt+T остаётся за игрой: там он переключает её собственный перевод и оригинал. Игра в окне
        не распозналась сама — пункт «Переводить окно…» в меню значка в трее или кнопка выше.
      </Hint>
      {busy.length > 0 && (
        <p className="mt-2 text-[12.5px] text-warn">
          {busy.map((k) => names[k] || k).join(", ")} {busy.length > 1 ? "заняты" : "занята"} другой программой (например,
          оверлеем видеокарты AMD или NVIDIA) — эти действия есть в меню значка в трее.
        </p>
      )}
    </Panel>
  )
}

function WindowsPanel() {
  const cfg = useApp((s) => s.liveSt?.settings) || {}
  const list = (items: string[] | undefined, key: "live_always" | "live_never") =>
    items && items.length ? (
      <div className="flex flex-col">
        {items.map((p) => (
          <div key={p} className="flex items-center gap-2 border-b border-hairline py-1.5 last:border-b-0">
            <PathText className="flex-1">{p}</PathText>
            <Button variant="ghost" size="icon-xs" aria-label="Убрать" onClick={() => removeLiveListItem(key, p)}>
              <XIcon />
            </Button>
          </div>
        ))}
      </div>
    ) : (
      <span className="text-[12.5px] text-faint">Пусто</span>
    )
  return (
    <Panel title="Какие окна переводятся" state="done">
      <Hint>
        Сами: игры из «Моих игр», игры, которые Windows знает по игровой панели Xbox, игры в окне, если рядом с их exe файлы
        игрового движка (Unity, Ren'Py, RPG Maker, Unreal, Godot, GameMaker…) или они русифицированы программой, и любые окна на
        весь экран. Браузеры, мессенджеры, плееры и банковские программы — никогда: их экран даже не распознаётся.
      </Hint>
      <div className="mt-4 grid grid-cols-2 gap-4">
        <div className="rounded-lg border border-hairline p-3">
          <div className="hud-label mb-2">Всегда переводить</div>
          {list(cfg.live_always, "live_always")}
        </div>
        <div className="rounded-lg border border-hairline p-3">
          <div className="hud-label mb-2">Никогда не переводить</div>
          {list(cfg.live_never, "live_never")}
        </div>
      </div>
    </Panel>
  )
}

function FeedPanel() {
  const feed = useApp((s) => s.liveSt?.recent) || []
  return (
    <Panel title="Последние переводы" state={feed.length ? "done" : "todo"} flush>
      {feed.length === 0 ? (
        <div className="px-4 py-4 text-[12.5px] text-faint">Здесь появятся переведённые фразы.</div>
      ) : (
        <div className="selectable flex max-h-[300px] flex-col overflow-y-auto">
          {feed.map((r, i) => (
            <div key={i} className="grid grid-cols-2 gap-4 border-b border-hairline px-4 py-2 last:border-b-0">
              <span className="font-mono text-[11.5px] text-faint">{r.src}</span>
              <span className="text-[13px] text-foreground">{r.tr}</span>
            </div>
          ))}
        </div>
      )}
    </Panel>
  )
}
