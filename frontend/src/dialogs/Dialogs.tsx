import type { ReactNode } from "react"
import {
  ArrowCounterClockwiseIcon,
  ArrowsClockwiseIcon,
  BroadcastIcon,
  CheckCircleIcon,
  CheckIcon,
  CopyIcon,
  DatabaseIcon,
  DownloadSimpleIcon,
  EyeIcon,
  EyeSlashIcon,
  FileTextIcon,
  FolderIcon,
  FolderOpenIcon,
  GameControllerIcon,
  ImageIcon,
  InfoIcon,
  LinkIcon,
  MagnifyingGlassIcon,
  PackageIcon,
  PaperPlaneTiltIcon,
  PencilSimpleIcon,
  PlayIcon,
  ShieldCheckIcon,
  TrashIcon,
  TranslateIcon,
  WarningIcon,
} from "@phosphor-icons/react"

import { Button } from "@/components/ui/button"
import { Switch } from "@/components/ui/switch"
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog"
import {
  AlertDialog,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog"
import { Msg, PathText, ProgressBox, Tag } from "@/components/hud"
import { Cover, SOURCE_LONG } from "@/components/Cover"
import { api } from "@/lib/api"
import { lowerFirst } from "@/lib/format"
import {
  answerAsk,
  closeCoverage,
  closeExport,
  closeGame,
  closeImport,
  closePreview,
  copyReport,
  copyText,
  gameAction,
  openPreview,
  pickExportDir,
  pickImportGame,
  runCoverage,
  runExport,
  runImport,
  setExportCredit,
  setHelp,
  start,
  useApp,
} from "@/lib/store"
import type { LibGame } from "@/lib/types"
import { cn } from "@/lib/utils"
import { GpuHelpDialog } from "./GpuHelp"
import { Shell } from "./Shell"

export function Dialogs() {
  return (
    <>
      <HelpDialog />
      <GpuHelpDialog />
      <GameDialog />
      <ImportDialog />
      <ExportDialog />
      <PreviewDialog />
      <CoverageDialog />
      <AskDialog />
    </>
  )
}

/* ---------------- помощь ---------------- */

function HelpDialog() {
  const open = useApp((s) => s.helpOpen)
  const init = useApp((s) => s.init)!
  const perks = [
    "Игра не определяется, перевод не встраивается, «квадратики» вместо букв",
    "Живой перевод не видит игру или перекрывает нужное",
    "Новый движок или игра, которую хочется поддержать",
    "Идеи, замечания и просто вопросы «а можно ли…»",
  ]
  return (
    <Shell
      open={open}
      onClose={() => setHelp(false)}
      kicker="помощь · вопросы и ошибки"
      title="Что-то не получается?"
      description="Пишите — разберёмся. Программу делает один человек, и каждое сообщение читается."
      width={560}
    >
      <ul className="flex flex-col gap-2">
        {perks.map((p) => (
          <li key={p} className="flex items-start gap-2.5 text-[13px] text-dim">
            <CheckIcon className="mt-0.5 size-4 shrink-0 text-signal" />
            {p}
          </li>
        ))}
      </ul>
      <div className="mt-5 grid grid-cols-2 gap-2">
        <Button size="lg" className="h-10" onClick={() => api().open_url(init.issues_url)}>
          <LinkIcon />
          Ошибки и обсуждения на GitHub
        </Button>
        <Button size="lg" variant="outline" className="h-10" onClick={copyReport}>
          <CopyIcon />
          Скопировать отчёт об ошибке
        </Button>
      </div>
      <p className="mt-2 text-[12px] text-faint">
        Версия, система, игра и журнал одним текстом — без ключей и личных путей. Вставьте его в сообщение и допишите, что
        случилось.
      </p>
      <div className="mt-5 flex items-center gap-3 rounded-lg border border-hairline px-4 py-3">
        <div className="min-w-0 flex-1">
          <div className="hud-label">или в Telegram — автору</div>
          <div className="selectable mt-1 font-mono text-[16px] text-foreground">@{init.author.telegram}</div>
        </div>
        <Button variant="ghost" size="icon" aria-label="Скопировать" onClick={() => copyText("@" + init.author.telegram)}>
          <CopyIcon />
        </Button>
        <Button variant="outline" onClick={() => api().open_url(init.author.url)}>
          <PaperPlaneTiltIcon />
          Написать в Telegram
        </Button>
      </div>
      <p className="mt-2 text-[12px] text-faint">Если дело в ошибке — приложите отчёт и скриншот того, что было на экране.</p>
    </Shell>
  )
}

/* ---------------- карточка игры ---------------- */

function StateBox({ tone, icon, title, text }: { tone: "warn" | "ok" | "info" | "live"; icon: ReactNode; title: string; text: string }) {
  return (
    <div
      className={cn(
        "flex items-start gap-3 rounded-lg bg-white/[0.03] px-3.5 py-2.5",
        tone === "warn" && "border-warn [&>svg]:text-warn",
        tone === "ok" && "border-ok [&>svg]:text-ok",
        tone === "info" && "border-white/25 [&>svg]:text-dim",
        tone === "live" && "border-live [&>svg]:text-live"
      )}
    >
      {icon}
      <div className="min-w-0">
        <div className="text-[13.5px] font-medium">{title}</div>
        <div className="mt-0.5 text-[12.5px] leading-[1.5] text-dim">{text}</div>
      </div>
    </div>
  )
}

function GameDialog() {
  const open = useApp((s) => s.gameOpen)
  const g = useApp((s) => s.current)
  if (!g) return null
  return (
    <Dialog open={open} onOpenChange={(o) => !o && closeGame()}>
      <DialogContent
        className="gap-0 overflow-hidden overflow-hidden rounded-xl border border-hairline p-0 text-[13px] ring-0 sm:max-w-none"
        style={{ width: "min(660px, calc(100vw - 48px))" }}
        // фокус не на «Играть»: случайный Enter не должен запускать игру
        onOpenAutoFocus={(e) => e.preventDefault()}
      >
        <GameCard g={g} />
      </DialogContent>
    </Dialog>
  )
}

function GameCard({ g }: { g: LibGame }) {
  const states: { tone: "warn" | "ok" | "info" | "live"; icon: ReactNode; title: string; text: string }[] = []
  if (g.russified && g.interrupted)
    states.push({
      tone: "warn",
      icon: <WarningIcon className="mt-0.5 size-4 shrink-0" />,
      title: "Русификация не закончена",
      text: "Программу закрыли посреди внедрения перевода — часть файлов (шрифты) не поставлена. Нажмите «Дописать перевод»: готовые строки возьмутся из памяти, заново ничего не переводится.",
    })
  else if (g.russified && g.intact === false)
    states.push({
      tone: "warn",
      icon: <WarningIcon className="mt-0.5 size-4 shrink-0" />,
      title: "Перевод слетел",
      text: "Игра обновилась или Steam проверил целостность файлов. Нажмите «Переустановить перевод» — готовые строки возьмутся из памяти, переведутся только новые.",
    })
  else if (g.russified) {
    const lines = g.total ? `Переведено ${g.translated ?? "?"} из ${g.total} строк` : "Игра русифицирована"
    const parts = [g.translator, g.date].filter(Boolean).join(" · ")
    states.push({
      tone: "ok",
      icon: <CheckCircleIcon className="mt-0.5 size-4 shrink-0" />,
      title: g.from_package ? "Установлен русификатор из архива" : "Игра на русском",
      text: lines + (parts ? " · " + parts : ""),
    })
  } else if (g.supported)
    states.push({
      tone: "info",
      icon: <InfoIcon className="mt-0.5 size-4 shrink-0" />,
      title: "Можно русифицировать",
      text: "Движок поддерживается: текст переведётся файлами, программа во время игры не нужна.",
    })
  else {
    const why = (g.sources || []).includes("xbox") ? "Файлы игр Game Pass / Microsoft Store защищены." : "Этот движок пока не переводится файлами."
    states.push({
      tone: "info",
      icon: <BroadcastIcon className="mt-0.5 size-4 shrink-0" />,
      title: "Только живой перевод",
      text: why + " Играйте с оверлеем: перевод появится поверх игры.",
    })
  }
  if (g.russified && g.safe_mode)
    states.push({
      tone: "info",
      icon: <ShieldCheckIcon className="mt-0.5 size-4 shrink-0" />,
      title: "Безопасный режим",
      text: "Перевод показывается на экране, а строки, по которым игра ищет уровни, предметы и события, в её файлах остались английскими. Если игра работает нормально и без него — нажмите «Обычный режим», чтобы перевод вписался в файлы целиком.",
    })
  if (g.live)
    states.push({
      tone: "live",
      icon: <BroadcastIcon className="mt-0.5 size-4 shrink-0" />,
      title: `Допереведено на лету: ${g.live}`,
      text: "Столько строк не нашлось при русификации — их перевела живая «доводка». Они войдут в архив-русификатор и в словарь при следующей русификации. «Полнота перевода» покажет, где они лежат в игре.",
    })

  const acts: { kind: "primary" | "outline" | "ghost"; icon: ReactNode; text: string; act: string }[] = []
  if (g.russified && g.interrupted) acts.push({ kind: "primary", icon: <ArrowsClockwiseIcon />, text: "Дописать перевод", act: "reapply" })
  else if (g.russified && g.intact === false)
    acts.push({ kind: "primary", icon: <ArrowsClockwiseIcon />, text: "Переустановить перевод", act: "reapply" })
  else if (!g.russified && g.supported) acts.push({ kind: "primary", icon: <TranslateIcon />, text: "Русифицировать", act: "russify" })
  acts.push({
    kind: g.russified && g.intact !== false ? "primary" : "outline",
    icon: <PlayIcon weight="fill" />,
    text: "Играть",
    act: "play",
  })
  if (!g.supported) acts.push({ kind: "outline", icon: <BroadcastIcon />, text: "Живой перевод", act: "live" })
  if (g.russified && !g.from_package) acts.push({ kind: "outline", icon: <PackageIcon />, text: "Создать файл русификатора", act: "export" })
  // игра ломается после русификации (не грузится уровень, не открывается дверь) — перевод только на экране
  if (g.russified && !g.from_package && (g.engine === "unity" || g.engine === "rpgmaker"))
    acts.push(
      g.safe_mode
        ? { kind: "outline", icon: <ShieldCheckIcon />, text: "Обычный режим", act: "safe_off" }
        : { kind: "outline", icon: <ShieldCheckIcon />, text: "Безопасный режим", act: "safe_on" }
    )
  if (g.russified) acts.push({ kind: "ghost", icon: <ArrowCounterClockwiseIcon />, text: "Откатить", act: "restore" })

  const links: { icon: ReactNode; text: string; act: string }[] = [{ icon: <FolderOpenIcon />, text: "Открыть папку", act: "folder" }]
  if (g.russified && g.engine === "unity") links.push({ icon: <LinkIcon />, text: "Ярлык на рабочий стол", act: "shortcut" })
  if (g.engine === "unity" && (g.russified || g.live)) links.push({ icon: <MagnifyingGlassIcon />, text: "Полнота перевода", act: "coverage" })
  if (g.russified) links.push({ icon: <CopyIcon />, text: "Скопировать отчёт о переводе", act: "trreport" })
  if (g.russified || g.total) {
    links.push({ icon: <DatabaseIcon />, text: "Таблица перевода", act: "table" })
    links.push({ icon: <PencilSimpleIcon />, text: "Загрузить исправления", act: "tableimport" })
  }
  links.push({ icon: <ImageIcon />, text: "Сменить обложку", act: "cover" })
  if (g.cover_custom) links.push({ icon: <ArrowCounterClockwiseIcon />, text: "Обычная обложка", act: "cover_reset" })
  if (g.hidden) {
    links.push({ icon: <EyeIcon />, text: "Вернуть в список", act: "unhide" })
    if ((g.sources || []).length === 1 && g.sources![0] === "manual") links.push({ icon: <TrashIcon />, text: "Забыть папку", act: "forget" })
  } else links.push({ icon: <EyeSlashIcon />, text: "Скрыть", act: "hide" })

  return (
    <>
      <div className="relative h-[210px] overflow-hidden bg-raised">
        <Cover g={g} big />
        <div className="absolute inset-x-0 bottom-0 h-28 bg-gradient-to-t from-popover to-transparent" />
        <div className="hud-label absolute top-0 left-0 flex h-9 items-center gap-3 bg-black/70 px-4">
          <span className="size-1.5 rounded-full bg-signal" />
          карточка игры
        </div>
      </div>
      <div className="flex flex-col gap-4 px-5 pb-5">
        <div className="-mt-6">
          <DialogTitle className="relative text-[24px] leading-tight font-medium">{g.title}</DialogTitle>
          <DialogDescription asChild>
            <div>
              <PathText className="mt-1">{g.path}</PathText>
            </div>
          </DialogDescription>
        </div>
        <div className="flex flex-wrap gap-1.5">
          <Tag tone={g.supported ? "signal" : "plain"}>
            <GameControllerIcon />
            {g.engine_title || "Движок не определён"}
          </Tag>
          {(g.sources || []).map((x) => (
            <Tag key={x}>{SOURCE_LONG[x] || x}</Tag>
          ))}
        </div>
        <div className="flex flex-col gap-2">
          {states.map((s) => (
            <StateBox key={s.title} {...s} />
          ))}
        </div>
        <div className="flex flex-wrap gap-2">
          {acts.map((a) => (
            <Button
              key={a.act}
              size="lg"
              variant={a.kind === "primary" ? "default" : a.kind}
              onClick={() => gameAction(a.act, g)}
            >
              {a.icon}
              {a.text}
            </Button>
          ))}
        </div>
        <div className="flex flex-wrap gap-1 border-t border-hairline pt-3">
          {links.map((l) => (
            <Button key={l.act} variant="ghost" size="sm" className="text-dim" onClick={() => gameAction(l.act, g)}>
              {l.icon}
              {l.text}
            </Button>
          ))}
        </div>
      </div>
    </>
  )
}

/* ---------------- установка архива ---------------- */

function PathPick({ label, path, onPick, children }: { label: string; path: string; onPick: () => void; children?: ReactNode }) {
  return (
    <div className="flex flex-col gap-1.5">
      <span className="hud-label">{label}</span>
      <div className="flex items-center gap-3 rounded-lg border border-hairline bg-[#09090b] px-3 py-2">
        <FolderIcon className="size-4 shrink-0 text-faint" />
        <PathText className="flex-1 text-[12px] text-dim">{path}</PathText>
        <Button variant="ghost" size="sm" onClick={onPick}>
          Изменить…
        </Button>
      </div>
      {children}
    </div>
  )
}

function ImportDialog() {
  const imp = useApp((s) => s.imp)
  const busy = useApp((s) => s.busy)
  if (!imp) return null
  const info = [
    imp.engine,
    imp.total ? `переведено ${imp.translated} из ${imp.total} строк` : "",
    imp.translator || "",
  ].filter(Boolean)
  return (
    <Shell
      open={imp.open}
      onClose={closeImport}
      kicker="установка русификатора"
      title={imp.title || "Установка русификатора"}
      description={
        <>
          {info.join(" · ")}
          {imp.created && <span className="block text-[12px] text-faint">создан {imp.created}</span>}
        </>
      }
      footer={
        <>
          <Button variant="ghost" onClick={closeImport}>
            Закрыть
          </Button>
          {!imp.done && (
            <Button disabled={!imp.check.ok || busy} onClick={runImport}>
              <DownloadSimpleIcon />
              Установить
            </Button>
          )}
        </>
      }
    >
      <div className="flex flex-col gap-4">
        <PathPick label="Папка игры" path={imp.game || "Игра не найдена — укажите папку"} onPick={pickImportGame}>
          <span
            className={cn(
              "text-[12.5px]",
              imp.check.ok ? (imp.check.exact ? "text-ok" : "text-warn") : "text-[#f2a5a8]"
            )}
          >
            {imp.check.text}
          </span>
        </PathPick>
        {imp.progress && <ProgressBox fraction={imp.progress.fraction} text={imp.progress.text} />}
        {imp.msgs.length > 0 && (
          <div className="flex flex-col gap-1.5">
            {imp.msgs.map((m, i) => (
              <Msg key={i} kind={m.kind}>
                {m.text}
              </Msg>
            ))}
          </div>
        )}
      </div>
    </Shell>
  )
}

/* ---------------- архив-русификатор ---------------- */

function ExportDialog() {
  const exp = useApp((s) => s.exp)
  if (!exp) return null
  return (
    <Shell
      open={exp.open}
      onClose={closeExport}
      kicker="файл русификатора"
      title="Файл русификатора"
      description={
        <>
          Архив с установщиком для <b className="font-medium text-foreground">«{exp.gameName}»</b>. Отправьте его другу: он
          распакует архив, запустит «Установить.exe» — и его копия игры станет русской. Программа ему не нужна.
        </>
      }
      footer={
        <>
          <Button variant="ghost" onClick={closeExport}>
            Закрыть
          </Button>
          {!exp.done && (
            <Button disabled={exp.running} onClick={runExport}>
              <PackageIcon />
              Создать архив
            </Button>
          )}
        </>
      }
    >
      <div className="flex flex-col gap-4">
        <PathPick label="Куда сохранить архив" path={exp.dir} onPick={pickExportDir} />
        <label className="flex items-start gap-3 rounded-lg border border-hairline px-3.5 py-3">
          <Switch className="mt-0.5" checked={exp.credit} onCheckedChange={setExportCredit} />
          <div>
            <div className="text-[13.5px] font-medium">Надпись о программе в игре</div>
            <div className="mt-0.5 text-[12.5px] leading-[1.5] text-faint">
              Небольшая полупрозрачная строка в главном меню: «Автоперевод: Русификатор игр · github.com/sgfsd/game-russificator».
              Во время игры её нет.
            </div>
          </div>
        </label>
        {exp.progress && <ProgressBox fraction={exp.progress.fraction} text={exp.progress.text} />}
        {exp.done && (
          <div className="flex items-center gap-3 border border-ok/30 bg-ok/[0.06] px-3.5 py-3">
            <CheckCircleIcon className="size-5 shrink-0 text-ok" />
            <div className="min-w-0 flex-1">
              <div className="selectable truncate text-[13.5px] font-medium">{exp.done.name}</div>
              <div className="hud-num text-[11.5px] text-faint">{exp.done.meta}</div>
            </div>
            <Button variant="outline" size="sm" onClick={() => api().reveal(exp.done!.path)}>
              <FolderOpenIcon />
              Показать
            </Button>
          </div>
        )}
        {exp.msgs.length > 0 && (
          <div className="flex flex-col gap-1.5">
            {exp.msgs.map((m, i) => (
              <Msg key={i} kind={m.kind}>
                {m.text}
              </Msg>
            ))}
          </div>
        )}
      </div>
    </Shell>
  )
}

/* ---------------- пробный перевод ---------------- */

function PreviewDialog() {
  const pv = useApp((s) => s.preview)
  if (!pv) return null
  const r = pv.result
  return (
    <Shell
      open={pv.open}
      onClose={closePreview}
      kicker="пробный перевод · 20 строк"
      title="Пробный перевод"
      width={760}
      description={
        <>
          Двадцать строк из разных мест игры <b className="font-medium text-foreground">«{pv.gameName}»</b>, переведённые
          выбранным способом, — чтобы оценить качество до полного перевода. Игра не меняется, а переведённое запомнится.
        </>
      }
      footer={
        <>
          <Button variant="ghost" onClick={closePreview}>
            Закрыть
          </Button>
          <Button variant="outline" disabled={pv.busy} onClick={() => openPreview(pv.round + 1)}>
            <ArrowsClockwiseIcon />
            Другие строки
          </Button>
          <Button
            disabled={pv.busy}
            onClick={() => {
              closePreview()
              start()
            }}
          >
            <PlayIcon weight="fill" />
            Русифицировать
          </Button>
        </>
      }
    >
      {pv.status && <ProgressBox fraction={null} text={pv.status} />}
      {pv.error && <Msg kind="e">{pv.error}</Msg>}
      {r && (
        <div className="flex flex-col gap-3">
          <Msg kind="n" icon="search">
            {r.translator}
            {r.lang && r.lang !== "en" ? " · язык игры: " + r.lang_name : ""}. Найдено: {lowerFirst(r.found)}
          </Msg>
          <div className="rounded-lg border border-hairline">
            <div className="grid grid-cols-2 border-b border-hairline bg-white/[0.02]">
              <div className="hud-label px-3 py-2">Оригинал</div>
              <div className="hud-label border-l border-hairline px-3 py-2">Перевод</div>
            </div>
            {r.pairs.map((p, i) => (
              <div key={i} className="selectable grid grid-cols-2 border-b border-hairline last:border-b-0">
                <div className="px-3 py-2 font-mono text-[12px] leading-[1.55] break-words text-faint">{p.source}</div>
                <div className="border-l border-hairline px-3 py-2 text-[13px] leading-[1.55] break-words">
                  {p.translation ? (
                    <span className="text-foreground">{p.translation}</span>
                  ) : (
                    <span className="text-warn">не перевелось: {p.problem}</span>
                  )}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </Shell>
  )
}

/* ---------------- полнота перевода (Unity) ---------------- */

function CoverageDialog() {
  const cov = useApp((s) => s.cov)
  if (!cov) return null
  const rep = cov.report
  let body: ReactNode
  if (cov.error) body = <Msg kind="e">{cov.error}</Msg>
  else if (!cov.loaded) body = null
  else if (!rep)
    body = (
      <Msg kind="n">
        {cov.missed ? (
          <>
            Во время игры найдено строк, которых не было в словаре: <b className="font-medium text-foreground">{cov.missed}</b>.
            Нажмите «Проверить» — программа найдёт, где каждая лежит в файлах игры (займёт столько же, сколько русификация).
          </>
        ) : (
          "Пока пусто: во время игры живому переводу ещё ничего не досталось. Поиграйте с русификацией (живой перевод включается сам) и зайдите сюда снова — здесь появится всё, что игра показала, а заранее найдено не было."
        )}
      </Msg>
    )
  else if (!rep.total)
    body = (
      <Msg kind="ok">Всё, что игра показала во время игры, было в словаре — пропусков нет ({rep.date}).</Msg>
    )
  else {
    const items = rep.items || []
    const kinds = rep.kinds || {}
    body = (
      <div className="flex flex-col gap-4">
        <div className="text-[12.5px] text-faint">
          Проверено {rep.date}. Строк, которых не было в словаре: <b className="font-medium text-foreground">{rep.total}</b>.
        </div>
        <div className="flex flex-wrap gap-1.5">
          {Object.keys(kinds)
            .filter((k) => rep.counts[k])
            .map((k) => (
              <Tag key={k}>
                {kinds[k].title}: {rep.counts[k]}
              </Tag>
            ))}
        </div>
        {Object.keys(kinds).map((k) => {
          const group = items.filter((m) => m.kind === k)
          if (!group.length) return null
          const shown = group.slice(0, 150)
          return (
            <div key={k} className="rounded-lg border border-hairline">
              <div className="flex items-center gap-2 border-b border-hairline px-3 py-2">
                <span className="text-[13.5px] font-medium">{kinds[k].title}</span>
                <span className="hud-num text-[11px] text-faint">{group.length}</span>
              </div>
              <div className="px-3 py-2 text-[12px] text-faint">{kinds[k].about}</div>
              {shown.map((m, i) => (
                <div key={i} className="selectable border-t border-hairline px-3 py-1.5">
                  <div className="text-[12.5px] text-foreground">{m.text}</div>
                  {m.where && <div className="font-mono text-[11px] text-faint">где: {m.where}</div>}
                  {m.note && <div className="font-mono text-[11px] text-faint">{m.note}</div>}
                </div>
              ))}
              {group.length > shown.length && (
                <div className="border-t border-hairline px-3 py-1.5 text-[12px] text-faint">
                  …и ещё {group.length - shown.length} — все в отчёте.
                </div>
              )}
            </div>
          )
        })}
      </div>
    )
  }
  return (
    <Shell
      open={cov.open}
      onClose={closeCoverage}
      kicker="полнота перевода · unity"
      title="Полнота перевода"
      width={720}
      description={
        <>
          Что игра <b className="font-medium text-foreground">«{cov.game.title}»</b> показала на экране, а при русификации
          найдено не было. Такие строки переводятся на лету, входят в архив-русификатор и при следующей русификации — в основной
          словарь. Проверка находит, где каждая лежит в файлах игры.
        </>
      }
      footer={
        <>
          {cov.file && (
            <Button variant="ghost" onClick={() => api().open_file(cov.file)}>
              <FileTextIcon />
              Открыть отчёт
            </Button>
          )}
          <Button variant="ghost" onClick={closeCoverage}>
            Закрыть
          </Button>
          <Button disabled={cov.running} onClick={runCoverage}>
            <MagnifyingGlassIcon />
            Проверить
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-3">
        {cov.progress && <ProgressBox fraction={cov.progress.fraction} text={cov.progress.text} />}
        {body}
      </div>
    </Shell>
  )
}

/* ---------------- подтверждение ---------------- */

function AskDialog() {
  const ask = useApp((s) => s.ask)
  return (
    <AlertDialog open={!!ask} onOpenChange={(o) => !o && answerAsk(null)}>
      <AlertDialogContent className="gap-0 overflow-hidden rounded-xl border border-hairline p-0 ring-0 data-[size=default]:sm:max-w-[480px]">
        {ask && (
          <>
            <div className="flex h-9 items-center gap-3 border-b border-hairline px-4">
              <span className="h-3 w-[3px] bg-warn" />
              <span className="hud-label">подтверждение</span>
            </div>
            <div className="px-5 pt-4 pb-5">
              <AlertDialogTitle className="text-[18px] leading-tight font-medium">{ask.title}</AlertDialogTitle>
              <AlertDialogDescription className="mt-2 text-[13px] leading-[1.55] text-dim">{ask.text}</AlertDialogDescription>
            </div>
            <div className="flex flex-wrap justify-end gap-2 border-t border-hairline px-5 py-3">
              <Button variant="ghost" onClick={() => answerAsk(null)}>
                Отмена
              </Button>
              {ask.kind === "choice" ? (
                <>
                  <Button variant="outline" onClick={() => answerAsk("alt")}>
                    {ask.alt}
                  </Button>
                  <Button autoFocus onClick={() => answerAsk("main")}>
                    {ask.main}
                  </Button>
                </>
              ) : (
                <Button autoFocus onClick={() => answerAsk("main")}>
                  {ask.ok}
                </Button>
              )}
            </div>
          </>
        )}
      </AlertDialogContent>
    </AlertDialog>
  )
}
