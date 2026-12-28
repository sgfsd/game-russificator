/* Состояние и действия интерфейса. Логика — та же, что была в прежнем app.js: те же вызовы
   Python, те же тексты и порядок шагов; поменялся только способ рисовать. */

import { create } from "zustand"
import { toast } from "sonner"

import { api } from "./api"
import { projectProgress } from "./runProgress"
import { clock, lowerFirst, parentDir, samePath, size } from "./format"
import type {
  GpuHelpInfo,
  BackendEvent,
  CoverageReport,
  Detected,
  Hardware,
  Init,
  LibGame,
  Mode,
  ModelsOverview,
  OverlayStatus,
  Provider,
  UpdateInfo,
} from "./types"

export type Page = "main" | "run" | "games" | "live" | "models" | "settings"
export type MsgKind = "e" | "w" | "n" | "ok"
export interface Msg {
  kind: MsgKind
  text: string
}

export const STAGES: [string, string][] = [
  ["detect", "Движок"],
  ["prepare", "Подготовка"],
  ["extract", "Извлечение"],
  ["translator", "Переводчик"],
  ["translate", "Перевод"],
  ["inject", "Внедрение"],
  ["font", "Шрифт"],
]

export const MODE_TITLE: Record<Mode, string> = {
  machine: "машинный перевод",
  local: "нейросеть на ПК",
  cloud: "облачная нейросеть",
}

export const MODEL_PICKS = 12

interface Bar {
  fraction: number | null
  text: string
}
interface DlBox extends Bar {
  visible: boolean
  notes: string[]
}
export interface LocalFail {
  id: string
  title: string
  sizeGb: number
  error: string
  cancelled: boolean
  partial: number
  urls: string[]
  log: string
  manualOpen: boolean
}
export type StageState = "done" | "active" | "fail"
export interface RunLog {
  id: number
  t: string
  msg: string
  cls: "" | "s" | "w" | "e"
}
export interface RunResult {
  kind: "ok" | "warn" | "err"
  title: string
  text: string
  stats: [string, number][]
  msgs: { kind: MsgKind; icon: string; text: string }[]
  injected: boolean
  ok: boolean
  /* Linux и Steam Deck: что вписать в «Параметры запуска» игры в Steam (BepInEx под Proton) */
  launchOptions: string
}
export interface RunState {
  title: string
  sub: string
  stage: string | null
  stages: Record<string, StageState>
  fraction: number | null
  progTitle: string
  progMsg: string
  done: number
  total: number
  log: RunLog[]
  result: RunResult | null
  stopping: boolean
  pulses: number
  startedAt: number
  finishedAt: number
}
export interface CloudState {
  url: string
  model: string
  key: string
  remember: boolean
  models: string[]
  hint: string
  refreshing: boolean
  test: { state: "idle" | "busy" | "ok" | "err"; text: string }
}
export interface LibState {
  games: LibGame[]
  filter: string
  search: string
  loaded: boolean
  scanning: boolean
  scannedAt: number
  status: string
  statusBusy: boolean
}
export interface ImportState {
  open: boolean
  path: string
  game: string
  title: string
  engine: string
  total?: number
  translated?: number
  translator?: string
  created?: string
  check: { ok: boolean; exact: boolean; text: string }
  progress: Bar | null
  msgs: Msg[]
  done: boolean
}
export interface ExportState {
  open: boolean
  gameName: string
  dir: string
  credit: boolean
  running: boolean
  progress: Bar | null
  done: { name: string; meta: string; path: string } | null
  msgs: Msg[]
}
export interface PreviewState {
  open: boolean
  gameName: string
  round: number
  status: string | null
  error: string
  busy: boolean
  result: {
    translator: string
    lang?: string
    lang_name?: string
    found?: string
    pairs: { source: string; translation?: string; problem?: string }[]
  } | null
}
export interface CoverageState {
  open: boolean
  game: LibGame
  report: CoverageReport | null
  missed: number
  loaded: boolean
  running: boolean
  progress: Bar | null
  error: string
  file: string
}
interface AskState {
  title: string
  text: string
  ok?: string
  alt?: string
  main?: string
  resolve: (value: string | null) => void
}

export interface AppState {
  booted: boolean
  init: Init | null
  page: Page
  game: Detected | null
  mode: Mode
  provider: string
  preset: string | null
  useGpu: boolean
  cloud: CloudState
  hw: Hardware | null
  busy: boolean
  running: boolean
  inRun: boolean
  reuseNext: boolean
  downloads: Record<string, true>
  dl: { machine: DlBox; local: DlBox }
  localFail: LocalFail | null
  modelsDlText: string
  run: RunState
  lib: LibState
  current: LibGame | null
  gameOpen: boolean
  liveSt: OverlayStatus | null
  liveSwitching: "on" | "off" | null
  ocrRestarting: boolean
  update: UpdateInfo | null
  updInfo: string
  models: ModelsOverview | null
  libFolders: string[]
  helpOpen: boolean
  gpuHelp: { open: boolean; info: GpuHelpInfo | null; checking: boolean; checked: string } | null
  imp: ImportState | null
  exp: ExportState | null
  preview: PreviewState | null
  cov: CoverageState | null
  ask: (AskState & { kind: "confirm" | "choice" }) | null
}

const emptyRun = (): RunState => ({
  title: "Русификация",
  sub: "",
  stage: null,
  stages: {},
  fraction: null,
  progTitle: "Подготовка…",
  progMsg: "",
  done: 0,
  total: 0,
  log: [],
  result: null,
  stopping: false,
  pulses: 0,
  startedAt: 0,
  finishedAt: 0,
})

const hiddenBox = (): DlBox => ({ visible: false, fraction: null, text: "", notes: [] })

export const useApp = create<AppState>()(() => ({
  booted: false,
  init: null,
  page: "main",
  game: null,
  mode: "machine",
  provider: "deepseek",
  preset: null,
  useGpu: true,
  cloud: {
    url: "",
    model: "",
    key: "",
    remember: true,
    models: [],
    hint: "",
    refreshing: false,
    test: { state: "idle", text: "" },
  },
  hw: null,
  busy: false,
  running: false,
  inRun: false,
  reuseNext: false,
  downloads: {},
  dl: { machine: hiddenBox(), local: hiddenBox() },
  localFail: null,
  modelsDlText: "",
  run: emptyRun(),
  lib: {
    games: [],
    filter: "all",
    search: "",
    loaded: false,
    scanning: false,
    scannedAt: 0,
    status: "",
    statusBusy: false,
  },
  current: null,
  gameOpen: false,
  liveSt: null,
  liveSwitching: null,
  ocrRestarting: false,
  update: null,
  updInfo: "Раз в 12 часов программа смотрит, не вышла ли новая версия на GitHub. Сама ничего не скачивает.",
  models: null,
  libFolders: [],
  helpOpen: false,
  gpuHelp: null,
  imp: null,
  exp: null,
  preview: null,
  cov: null,
  ask: null,
}))

const get = useApp.getState
const set = useApp.setState

/* ---------------- мелочи ---------------- */

export function notify(text: string | undefined, isError = false) {
  const msg = text || (isError ? "Что-то пошло не так" : "Готово")
  // длинное сообщение («Подхвачены данные прошлой версии…») держится дольше — успеть прочитать
  const duration = Math.min(10000, Math.max(isError ? 6000 : 3000, msg.length * 55))
  if (isError) toast.error(msg, { duration })
  else toast(msg, { duration })
}

export async function copyText(text: string, done = "") {
  try {
    await navigator.clipboard.writeText(text)
  } catch {
    const ta = document.createElement("textarea")
    ta.value = text
    document.body.appendChild(ta)
    ta.select()
    document.execCommand("copy")
    ta.remove()
  }
  notify(done || "Скопировано: " + text)
}

export function confirmBox(title: string, text: string, ok = "Да"): Promise<boolean> {
  return new Promise((resolve) => {
    set({ ask: { kind: "confirm", title, text, ok, resolve: (v) => resolve(v === "main") } })
  })
}

/** Выбор из двух действий: "main" | "alt"; закрыли окно — null */
export function choiceBox(title: string, text: string, alt: string, main: string): Promise<string | null> {
  return new Promise((resolve) => {
    set({ ask: { kind: "choice", title, text, alt, main, resolve } })
  })
}

export function answerAsk(value: string | null) {
  const a = get().ask
  set({ ask: null })
  a?.resolve(value)
}

export const providerOf = (s: AppState): Provider | undefined =>
  s.init?.providers.find((p) => p.id === s.provider)

/** Кто переводит — подпись узла на нитях и в «Состоянии». */
export function translatorLabel(s: AppState): { node: string; sub: string } {
  if (s.mode === "machine") {
    const hy = machineIsHymt(s)
    return { node: hy ? "Hy-MT2" : "OPUS-MT", sub: "офлайн · " + (hy && s.useGpu ? "видеокарта" : "процессор") }
  }
  if (s.mode === "local") {
    const custom = s.init?.settings.local_custom_model
    const p = s.init?.presets.find((x) => x.id === s.preset)
    return {
      node: custom ? "Своя GGUF" : p ? p.title.split(" —")[0] : "Gemma 4",
      sub: "офлайн · " + (s.useGpu ? "видеокарта" : "процессор"),
    }
  }
  const p = providerOf(s)
  return { node: p ? p.title.replace(/\s*\(.*\)$/, "") : "API", sub: s.cloud.model.trim() || "облако" }
}

/* ---------------- запуск ---------------- */

export async function boot() {
  const init = await api().init()
  const st = init.settings
  const mode = (["machine", "local", "cloud"].includes(String(st.mode)) ? st.mode : "machine") as Mode
  set({
    init,
    booted: true,
    mode,
    provider: st.cloud_provider || "deepseek",
    preset: st.local_model || null,
    useGpu: st.local_gpu !== false,
  })
  applyProvider(get().provider, true)
  loadHardware()
  if (st.game_dir) detectGame(st.game_dir, true)
  api()
    .overlay_status()
    .then((x) => set({ liveSt: x }))
  if (init.migrated) notify(init.migrated)
  setTimeout(() => checkUpdate(false), 2500)
}

export async function checkUpdate(force: boolean) {
  const u = await api().check_update(!!force)
  set({ update: u })
  if (force) {
    set({
      updInfo: u.error
        ? "Не удалось проверить: нет связи с GitHub."
        : u.available
          ? `Доступна версия ${u.version} (у вас ${u.current}).`
          : `У вас последняя версия (${u.current}).`,
    })
    if (u.available) notify(`Вышла версия ${u.version}`)
  }
}

/* ---------------- навигация ---------------- */

let liveTimer: ReturnType<typeof setInterval> | null = null

export function showPage(name: Page) {
  // идёт русификация — «Русификация» показывает её ход; закончилась или остановлена — снова выбор
  // игры и способа перевода
  const s = get()
  let page = name
  if (s.running && page === "main") {
    if (s.inRun) page = "run"
    else {
      set({ running: false })
      if (s.game) detectGame(s.game.path, true)
    }
  }
  set({ page })
  if (page === "models") loadModels()
  if (page === "games") loadLibrary(false)
  if (page === "settings") loadLibFolders()
  if (page === "live") startLivePolling()
  else stopLivePolling()
}

/* ---------------- игра ---------------- */

export async function pickGame() {
  const d = await api().pick_folder()
  if (d) detectGame(d)
}

export async function detectGame(path: string, quiet = false) {
  const r = await api().detect(path)
  if (!r.ok) {
    if (!quiet) notify(r.error, true)
    set({ game: null })
    return
  }
  if (r.moved_from && !quiet) notify(`Взял корень игры — папку, где лежит её .exe: ${r.path}`)
  set({ game: { ...r, path: r.path || path } })
}

/* ---------------- способы перевода ---------------- */

export function selectMode(mode: Mode, silent = false) {
  set({ mode })
  if (!silent) api().save_settings({ mode })
}

export async function loadHardware() {
  const hw = await api().hardware()
  set({ hw, preset: get().preset || hw.recommended })
}

export function choosePreset(id: string) {
  set({ preset: id })
  api().save_settings({ local_model: id })
}

export async function downloadPreset(id: string) {
  choosePreset(id)
  const r = await api().download_local(id)
  if (!r.ok) return notify(r.error, true)
  startDownloadUi("local:" + id)
}

export async function downloadMachine() {
  const r = await api().download_machine()
  if (!r.ok) return notify(r.error, true)
  startDownloadUi("machine")
}

/* ---------------- машинный перевод: Hy-MT2 или OPUS-MT ---------------- */

export const HYMT_ID = "hymt2-1.8b"

export function machineIsHymt(s: AppState) {
  return (s.init?.machine.engine || HYMT_ID) === HYMT_ID
}

export async function chooseMachine(id: "opus" | typeof HYMT_ID) {
  const init = get().init
  if (!init) return
  set({ init: { ...init, machine: { ...init.machine, choice: id, engine: id } } })
  await api().save_settings({ machine_model: id })
  const machine = await api().machine_info()
  const cur = get().init
  if (cur) set({ init: { ...cur, machine } })
}

export async function downloadHymt() {
  const r = await api().download_local(HYMT_ID)
  if (!r.ok) return notify(r.error, true)
  startDownloadUi("local:" + HYMT_ID)
}

export function setGpu(on: boolean) {
  set({ useGpu: on })
  api().save_settings({ local_gpu: on })
}

/* ---------------- облако ---------------- */

export function applyProvider(id: string, fromSettings = false) {
  const s = get()
  if (!s.init) return
  const p = s.init.providers.find((x) => x.id === id) || s.init.providers[0]
  const st = s.init.settings
  const same = fromSettings && st.cloud_provider === id
  set({
    provider: id,
    cloud: {
      ...s.cloud,
      url: same && st.cloud_base_url ? st.cloud_base_url : p.base_url,
      model: same && st.cloud_model ? st.cloud_model : p.model,
      key: "",
      models: [],
      hint: "Кнопка справа от поля загрузит актуальный список моделей провайдера.",
      test: { state: "idle", text: "" },
    },
  })
  if (!fromSettings) saveCloud()
}

export function setCloud(patch: Partial<CloudState>) {
  set({ cloud: { ...get().cloud, ...patch } })
}

export function saveCloud() {
  const s = get()
  if (!s.init) return
  const url = s.cloud.url.trim()
  const model = s.cloud.model.trim()
  set({
    init: {
      ...s.init,
      settings: { ...s.init.settings, cloud_provider: s.provider, cloud_base_url: url, cloud_model: model },
    },
  })
  api().save_settings({ cloud_provider: s.provider, cloud_base_url: url, cloud_model: model })
}

export async function storeKey() {
  const s = get()
  if (!s.init) return
  const key = s.cloud.key.trim()
  const remember = s.cloud.remember
  if (!key && !s.init.saved_keys[s.provider]) return
  if (!key && remember) return
  const r = await api().set_api_key(s.provider, key, remember)
  const init = get().init!
  set({ init: { ...init, saved_keys: { ...init.saved_keys, [s.provider]: r.saved } } })
}

export async function refreshModels() {
  const s = get()
  setCloud({ refreshing: true })
  const r = await api().list_models(s.provider, s.cloud.url.trim(), s.cloud.key.trim())
  setCloud({ refreshing: false })
  if (!r.ok) {
    setCloud({ hint: "Не удалось получить список: " + r.error })
    return
  }
  const models = r.models || []
  const cur = get().cloud.model.trim()
  if (models.length && (!cur || !models.includes(cur))) {
    setCloud({ model: models[0] })
    saveCloud()
  }
  const n = models.length
  setCloud({
    models,
    hint: !n
      ? "Провайдер не вернул список моделей — впишите имя вручную."
      : n <= MODEL_PICKS
        ? `Доступно моделей: ${n}, подходящие для перевода — первыми.`
        : `Доступно моделей: ${n}. Здесь ${MODEL_PICKS} подходящих для перевода, все — в списке у поля.`,
  })
}

export function pickModel(model: string) {
  setCloud({ model })
  saveCloud()
}

export async function testCloud() {
  setCloud({ test: { state: "busy", text: "Проверяю…" } })
  await storeKey()
  const s = get()
  const r = await api().test_cloud(s.provider, s.cloud.url.trim(), s.cloud.model.trim(), s.cloud.key.trim())
  setCloud({ test: { state: r.ok ? "ok" : "err", text: r.ok ? "Работает: «" + r.sample + "»" : r.error || "" } })
}

/* ---------------- запуск ---------------- */

export function runInfo(s: AppState) {
  let hint = "Выберите папку с игрой."
  let can = !!s.game && !s.busy
  if (s.game && s.init) {
    if (s.mode === "cloud") {
      const p = providerOf(s)
      const hasKey = s.init.saved_keys[s.provider] || s.cloud.key.trim()
      if (p && p.needs_key && !hasKey) {
        hint = "Укажите API-ключ провайдера."
        can = false
      } else if (!s.cloud.model.trim()) {
        hint = "Укажите модель."
        can = false
      } else hint = `Перевод через ${p ? p.title : "API"}, модель ${s.cloud.model.trim()}.`
    } else if (s.mode === "local") {
      const p = s.init.presets.find((x) => x.id === s.preset)
      hint = s.init.settings.local_custom_model
        ? "Перевод своей моделью GGUF на этом ПК."
        : p
          ? `Перевод нейросетью ${p.title.split(" —")[0]} на этом ПК` +
            (p.installed ? "." : ` — модель скачается автоматически (${p.size_gb.toFixed(1).replace(".", ",")} ГБ).`)
          : "Выберите модель."
    } else if (machineIsHymt(s)) {
      const hy = s.init.machine.hymt
      hint =
        "Машинный перевод Hy-MT2 на этом ПК" +
        (hy.installed ? "." : ` — переводчик скачается автоматически (${hy.size_gb.toFixed(1).replace(".", ",")} ГБ).`)
    } else {
      hint =
        "Машинный перевод OPUS-MT офлайн" +
        (s.init.machine.installed ? "." : ` — модель скачается автоматически (~${s.init.machine.download_mb} МБ).`)
    }
    if (s.game.russified && s.game.interrupted)
      hint += " Прошлая русификация прервана — перевод поставится заново, готовые строки возьмутся из памяти."
    else if (s.game.russified && s.game.intact === false)
      hint += " Игра обновилась — перевод поставится заново, готовые строки возьмутся из памяти."
    else if (s.game.russified) hint += " Игра уже русифицирована — перевод будет обновлён."
    if (s.game.safe_mode)
      hint += " Безопасный режим: текст переводится на экране, данные, по которым игра что-то ищет, остаются английскими."
  }
  return {
    hint,
    can,
    canPreview: can && !s.busy,
    canRestore: !!s.game?.russified && !s.busy,
    canExport: !!s.game?.can_export && !s.busy,
    exportTitle:
      s.game && !s.game.can_export && s.game.export_reason
        ? s.game.export_reason
        : "Архив с установщиком — отправьте другу",
  }
}

function runOptions(extra: Record<string, unknown> = {}) {
  const s = get()
  return {
    game_dir: s.game!.path,
    mode: s.mode,
    local_model: s.preset || "",
    local_gpu: s.useGpu,
    cloud_provider: s.provider,
    cloud_base_url: s.cloud.url.trim(),
    cloud_model: s.cloud.model.trim(),
    api_key: s.cloud.key.trim(),
    ...extra,
  }
}

/* Пробный перевод: 20 строк из разных мест игры выбранным способом — до полного перевода. */
export async function openPreview(round: number) {
  const g = get().game
  if (!g) return
  await storeKey()
  set({
    preview: {
      open: true,
      gameName: g.name,
      round,
      status: "Ищу текст игры…",
      error: "",
      busy: true,
      result: null,
    },
  })
  const r = await api().preview(runOptions({ round }))
  if (!r.ok) {
    patchPreview({ status: null, busy: false, error: r.error || "" })
    return
  }
  set({ busy: true })
}

function patchPreview(patch: Partial<PreviewState>) {
  const p = get().preview
  if (p) set({ preview: { ...p, ...patch } })
}

export function closePreview() {
  patchPreview({ open: false })
}

function onPreviewDone(ev: BackendEvent) {
  set({ busy: false })
  if (!ev.ok) {
    patchPreview({ status: null, busy: false, error: ev.error })
    return
  }
  patchPreview({
    status: null,
    busy: false,
    error: "",
    result: {
      translator: ev.translator,
      lang: ev.lang,
      lang_name: ev.lang_name,
      found: ev.found,
      pairs: ev.pairs || [],
    },
  })
}

export async function start() {
  const s0 = get()
  if (!s0.game) return
  await storeKey()
  const s = get()
  const g = s.game!
  const opts: Record<string, unknown> = runOptions({
    reuse: !!(g.russified && g.intact === false) || !!s.reuseNext,
  })
  set({ reuseNext: false })
  if (!opts.reuse) {
    // игра уже переводилась другим способом или моделью — не стирать переведённое молча
    const pc = await api().progress_check(opts)
    if (pc && pc.ask) {
      const pick = await choiceBox(
        "У этой игры уже есть перевод",
        `Переведено ${pc.done} из ${pc.total} строк, способ — ${pc.old}. Сейчас выбран другой: ${pc.new}. ` +
          "«Продолжить» — готовые строки останутся, новым способом переведутся только оставшиеся. " +
          "«Перевести всё заново» — весь текст переведётся новым способом.",
        "Перевести всё заново",
        "Продолжить"
      )
      if (!pick) return
      opts.reuse = pick === "main"
    }
  }
  const r = await api().start(opts)
  if (!r.ok) return notify(r.error, true)
  set({
    running: true,
    inRun: true,
    busy: true,
    preview: get().preview ? { ...get().preview!, open: false } : null,
    run: {
      ...emptyRun(),
      title: g.name,
      sub: `${g.engine} · ${MODE_TITLE[s.mode]}`,
      progTitle: "Запуск…",
      startedAt: Date.now(),
    },
  })
  showPage("run")
}

export function stopRun() {
  api().cancel_task()
  patchRun({ stopping: true, progMsg: "Останавливаю… (текущий запрос будет завершён)" })
}

export function leaveResult() {
  set({ running: false })
  showPage("main")
  const g = get().game
  if (g) detectGame(g.path, true)
}

function patchRun(patch: Partial<RunState>) {
  set({ run: { ...get().run, ...patch } })
}

let logId = 0
function log(msg: string, cls: RunLog["cls"] = "") {
  const run = get().run
  const line = { id: ++logId, t: clock(), msg, cls }
  const lines = run.log.length > 1500 ? run.log.slice(-1200) : run.log
  patchRun({ log: [...lines, line] })
}

function markStage(id: string, state: StageState) {
  const cur = STAGES.findIndex((x) => x[0] === id)
  const stages: Record<string, StageState> = {}
  STAGES.forEach(([sid], idx) => {
    if (idx < cur) stages[sid] = "done"
    else if (idx === cur) stages[sid] = state
  })
  patchRun({ stages })
}

function finishRun(ev: BackendEvent) {
  const s = get()
  const ok = !!ev.success
  const errs: string[] = ev.errors || []
  let game = s.game
  if (game && ok && ev.injected) game = { ...game, russified: true, intact: true, live: !!ev.live }
  let stages: Record<string, StageState> = { ...s.run.stages }
  if (ok) stages = Object.fromEntries(STAGES.map(([id]) => [id, "done" as StageState]))
  else if (s.run.stage) {
    const cur = STAGES.findIndex((x) => x[0] === s.run.stage)
    stages = {}
    STAGES.forEach(([sid], idx) => {
      if (idx < cur) stages[sid] = "done"
      else if (idx === cur && !ev.cancelled) stages[sid] = "fail"
    })
  }
  const st = ev.stats || {}
  const summary = projectProgress(st)
  const kind: RunResult["kind"] = ok ? (summary.partial || ev.warnings?.length ? "warn" : "ok") : ev.cancelled ? "warn" : "err"
  const stats: [string, number][] = st.total
    ? (
        [
          ["Строк найдено", st.total],
          ["Слов", st.words],
          ["Переведено", st.translated],
          ["Из памяти", st.memory || 0],
          ["Пропущено", st.skipped || 0],
          ["Ошибки", st.failed || 0],
          ["В ожидании", summary.pending],
        ] as [string, number][]
      ).filter(([t, v]) => !["Слов", "В ожидании"].includes(t) || v)
    : []
  const msgs: RunResult["msgs"] = [
    ...(ev.found ? [{ kind: "n" as MsgKind, icon: "search", text: "Найдено: " + lowerFirst(ev.found) }] : []),
    ...errs.map((m) => ({ kind: "e" as MsgKind, icon: "x", text: m })),
    ...((ev.instructions || []) as string[]).map((m) => ({ kind: "n" as MsgKind, icon: "info", text: m })),
    ...((ev.warnings || []) as string[]).slice(0, 12).map((m) => ({ kind: "w" as MsgKind, icon: "alert", text: m })),
  ]
  if (ok && game && ev.injected) game = { ...game, can_export: true }
  set({ busy: false, inRun: false, game })
  patchRun({
    stages,
    stopping: false,
    finishedAt: Date.now(),
    fraction: summary.fraction,
    done: summary.done,
    total: summary.total,
    result: {
      kind,
      title: ok ? (summary.staticStrings !== null ? "Установлен статический перевод" : "Перевод установлен") : ev.cancelled ? "Остановлено" : "Не получилось",
      text: ok
        ? summary.staticStrings !== null
          ? `В файлы игры записано строк: ${summary.staticStrings}. Загрузчик не установлен.`
          : "Статистика относится к проекту. Проверьте результат в игре."
        : ev.cancelled
          ? "Прогресс перевода сохранён — при следующем запуске продолжим с того же места."
          : "Проверьте состояние игры и сообщения в журнале.",
      stats,
      msgs,
      injected: !!ev.injected,
      launchOptions: String(ev.launch_options || ""),
      ok,
    },
  })
  errs.forEach((e) => log(e, "e"))
  log(ok ? "Готово" : ev.cancelled ? "Остановлено" : "Завершено с ошибкой", ok ? "s" : "e")
  reloadInit()
}

/* ---------------- события Python ---------------- */

export function handleBackendEvent(ev: BackendEvent) {
  switch (ev.type) {
    case "stage": {
      patchRun({ stage: ev.id, progTitle: ev.title, progMsg: "", fraction: null })
      markStage(ev.id, "active")
      log(ev.title, "s")
      break
    }
    case "progress": {
      const f = ev.total ? ev.done / ev.total : 1
      const run = get().run
      patchRun({
        fraction: Math.max(0, Math.min(1, f)),
        progTitle: "Перевод",
        progMsg: run.stopping ? run.progMsg : ev.message || "",
        done: ev.done || 0,
        total: ev.total || 0,
        pulses: run.pulses + 1,
      })
      break
    }
    case "status": {
      const run = get().run
      patchRun({
        fraction: ev.fraction == null ? null : ev.fraction,
        progMsg: run.stopping ? run.progMsg : ev.message ?? run.progMsg,
        pulses: run.pulses + 1,
      })
      break
    }
    case "log":
      log(ev.message, ev.level === "warning" ? "w" : ev.level === "error" ? "e" : "")
      break
    case "run_finished":
      finishRun(ev)
      break
    case "library_progress":
      if (get().lib.scanning) patchLib({ status: ev.message, statusBusy: true })
      break
    case "library":
      onLibrary(ev)
      break
    case "game_status":
      onGameStatus(ev.game)
      break
    case "import":
      onImportProgress(ev)
      break
    case "import_done":
      onImportDone(ev)
      break
    case "download":
      onDownload(ev)
      break
    case "export":
      onExportProgress(ev)
      break
    case "export_done":
      onExportDone(ev)
      break
    case "coverage":
      onCoverageProgress(ev)
      break
    case "coverage_done":
      onCoverageDone(ev)
      break
    case "preview_status":
      patchPreview({ status: ev.message })
      break
    case "preview_done":
      onPreviewDone(ev)
      break
    case "task_error": {
      set({ busy: false, inRun: false })
      if (get().running) log(ev.message, "e")
      notify(ev.message, true)
      break
    }
  }
}

/* ---------------- загрузки ---------------- */

/* Загрузка Hy-MT2 (задача «local:hymt2-1.8b», как у нейросетей) показывается в панели машинного перевода. */
function dlBox(task: string): "machine" | "local" {
  return task === "machine" || task === "local:" + HYMT_ID ? "machine" : "local"
}

function startDownloadUi(task: string) {
  const s = get()
  const box = dlBox(task)
  set({
    downloads: { ...s.downloads, [task]: true },
    busy: true,
    dl: { ...s.dl, [box]: { visible: true, fraction: null, text: "Начинаю загрузку…", notes: [] } },
    localFail: task !== "machine" ? null : s.localFail,
    modelsDlText: "Идёт загрузка…",
  })
  if (get().page === "models") loadModels()
}

function onDownload(ev: BackendEvent) {
  const s = get()
  const key = dlBox(String(ev.task))
  const box = { ...s.dl[key] }
  if (ev.note && !ev.done && !ev.error) {
    box.visible = true
    box.notes = [...box.notes, `${clock()} — ${ev.note}`].slice(-4)
    set({ dl: { ...s.dl, [key]: box } })
    return
  }
  box.visible = true
  if (ev.fraction != null) box.fraction = ev.fraction
  else if (!ev.done && !ev.error) box.fraction = null
  box.text = ev.error ? "Ошибка: " + ev.error : ev.message || ""
  set({ dl: { ...s.dl, [key]: box }, modelsDlText: box.text })
  if (ev.done || ev.error) {
    const downloads = { ...get().downloads }
    delete downloads[ev.task]
    set({ downloads, busy: false })
    if (ev.done) {
      notify(ev.message || "Готово")
      setTimeout(() => hideBox(key), 1500)
    } else if (!ev.cancelled) notify(ev.error, true)
    if (ev.error && String(ev.task).startsWith("local:")) {
      hideBox(key)
      showDlFail(ev)
    }
    reloadInit().then(() => {
      loadHardware()
      if (get().page === "models") loadModels()
    })
  }
}

function hideBox(key: "machine" | "local") {
  const s = get()
  set({ dl: { ...s.dl, [key]: { ...s.dl[key], visible: false } } })
}

/* Модель не скачалась: причина, сколько уже скачано, и все пути дальше. */
function showDlFail(ev: BackendEvent) {
  const id = String(ev.task).slice(6)
  const init = get().init
  const p = (id === HYMT_ID ? init?.machine.hymt : (init?.presets || []).find((x) => x.id === id)) || {
    title: "Модель",
    size_gb: 0,
  }
  set({
    localFail: {
      id,
      title: p.title,
      sizeGb: p.size_gb,
      error: ev.error || "",
      cancelled: !!ev.cancelled,
      partial: ev.partial || 0,
      urls: ev.urls || [],
      log: ev.log || "",
      manualOpen: false,
    },
  })
}

export function toggleManual() {
  const f = get().localFail
  if (f) set({ localFail: { ...f, manualOpen: !f.manualOpen } })
}

export async function retryDownload(id: string) {
  const r = await api().download_local(id)
  if (!r.ok) return notify(r.error, true)
  startDownloadUi("local:" + id)
}

export async function importLocalModel(id: string | null | undefined) {
  if (!id) return notify("Сначала выберите модель в списке.", true)
  const r = await api().import_local_model(id)
  if (!r.ok) {
    if (r.error) notify(r.error, true)
    return
  }
  startDownloadUi("local:" + id)
}

export async function reloadInit() {
  const keep = get().init?.settings || {}
  const init = await api().init()
  init.settings = { ...keep, ...init.settings }
  set({ init })
}

/* ---------------- модели ---------------- */

export async function loadModels() {
  const models = await api().models_overview()
  set({ models })
}

export async function deleteModel(kind: string, id: string) {
  const yes = await confirmBox(
    "Удалить модель?",
    "Файлы модели будут удалены с диска. Скачать её можно снова в любой момент.",
    "Удалить"
  )
  if (!yes) return
  const res = await api().delete_model(kind, id)
  if (!res.ok) notify(res.error, true)
  await reloadInit()
  loadModels()
}

export async function getModel(kind: string, id: string) {
  const res = kind === "machine" ? await api().download_machine() : await api().download_local(id)
  if (!res.ok) return notify(res.error, true)
  startDownloadUi(kind === "machine" ? "machine" : "local:" + id)
}

export async function clearMemory() {
  const yes = await confirmBox(
    "Очистить память переводов?",
    "Уже переведённые строки будут переводиться заново при следующих запусках.",
    "Очистить"
  )
  if (!yes) return
  await api().clear_memory()
  notify("Память переводов очищена")
  loadModels()
}

/* ---------------- настройки ---------------- */

export async function saveSetting(partial: Record<string, unknown>) {
  await api().save_settings(partial)
  const init = get().init
  if (init) set({ init: { ...init, settings: { ...init.settings, ...partial } } })
}

export async function pickDataDir() {
  const d = await api().pick_folder()
  if (!d) return
  await api().save_settings({ data_dir: d })
  await reloadInit()
  notify("Папка данных изменена")
}

export async function resetDataDir() {
  await api().save_settings({ data_dir: "" })
  await reloadInit()
}

export async function pickSettingFile(kind: "font" | "gguf") {
  const f = await api().pick_file(kind)
  if (f) saveSetting(kind === "font" ? { font_path: f } : { local_custom_model: f })
}

export async function loadLibFolders() {
  set({ libFolders: await api().library_folders() })
}

export async function addLibFolder() {
  const r = await api().library_add_folder()
  if (r.ok) {
    loadLibFolders()
    notify("Папка добавлена — ищу игры")
  }
}

export async function removeLibFolder(path: string) {
  await api().library_remove_folder(path)
  loadLibFolders()
}

/* ---------------- откат ---------------- */

export async function restoreGame(path: string | undefined, fromResult = false) {
  if (!path) return
  const yes = await confirmBox(
    "Откатить русификацию?",
    "Игре вернутся оригинальные файлы, все изменения русификатора будут удалены. Перевод сохранится в программе — повторная русификация будет быстрой.",
    "Откатить"
  )
  if (!yes) return
  const r = await api().restore(path)
  notify((r.notes || []).join(" ") || (r.ok ? "Оригинальные файлы возвращены" : r.error), !r.ok)
  if (fromResult) {
    set({ running: false })
    showPage("main")
  }
  detectGame(path, true)
}

/* ---------------- мои игры ---------------- */

function patchLib(patch: Partial<LibState>) {
  set({ lib: { ...get().lib, ...patch } })
}

function libSummary(games: LibGame[], scannedAt: number) {
  const n = games.length
  if (!n) return "Игры не найдены"
  const when = scannedAt
    ? new Date(scannedAt * 1000).toLocaleString("ru-RU", {
        day: "numeric",
        month: "long",
        hour: "2-digit",
        minute: "2-digit",
      })
    : ""
  return `Найдено игр: ${n}` + (when ? ` · список обновлён ${when}` : "")
}

export async function loadLibrary(refresh: boolean) {
  // список уже есть — показываем сразу, а состояние игр всё равно перечитываем с диска
  if (refresh) patchLib({ statusBusy: true })
  const r = await api().library(!!refresh)
  const games = r.games || []
  const scanning = !!r.scanning
  patchLib({
    games,
    scannedAt: r.scanned_at || 0,
    scanning,
    loaded: true,
    status: scanning
      ? games.length
        ? "Обновляю список игр…"
        : "Ищу игры на компьютере…"
      : libSummary(games, r.scanned_at || 0),
    statusBusy: scanning,
  })
}

function onLibrary(ev: BackendEvent) {
  const games: LibGame[] = ev.games || []
  patchLib({
    games,
    scanning: false,
    scannedAt: ev.scanned_at || 0,
    loaded: true,
    status: ev.error ? "Поиск прервался: " + ev.error : libSummary(games, ev.scanned_at || 0),
    statusBusy: false,
  })
}

export function setLibFilter(filter: string) {
  patchLib({ filter })
}
export function setLibSearch(search: string) {
  patchLib({ search })
}

export function gameKind(g: LibGame) {
  if (g.russified) return "russified"
  if (g.supported) return "supported"
  return "overlay"
}

function upsertGame(g: LibGame) {
  const games = [...get().lib.games]
  const i = games.findIndex((x) => samePath(x.path, g.path))
  if (i >= 0) games[i] = { ...games[i], ...g, path: games[i].path }
  else games.push(g)
  patchLib({ games })
  return games
}

/* Файлы игры изменились (русификация, архив, откат) — программа перечитала её состояние с диска. */
function onGameStatus(g: LibGame) {
  if (!g || !g.path) return
  const games = upsertGame(g)
  const s = get()
  if (s.current && samePath(s.current.path, g.path) && s.gameOpen) {
    set({ current: games.find((x) => samePath(x.path, g.path)) || s.current })
  }
  const sg = s.game
  if (
    sg &&
    samePath(sg.path, g.path) &&
    !s.running &&
    (!!sg.russified !== !!g.russified ||
      (g.russified && (sg.intact !== false) !== (g.intact !== false)) ||
      !!sg.from_package !== !!g.from_package)
  ) {
    detectGame(sg.path, true)
  }
}

export function openGame(g: LibGame | undefined, fresh = false) {
  if (!g) return
  set({ current: g, gameOpen: true })
  // карточку рисуем сразу, а состояние перечитываем с диска — придёт событием game_status
  if (!fresh) api().library_status(g.path)
}

export function closeGame() {
  set({ gameOpen: false })
}

export async function addGameFolder() {
  const r = await api().library_add("")
  if (r.ok && r.game) {
    upsertGame(r.game)
    openGame(r.game)
  } else if (r.error) notify(r.error, true)
}

export async function gameAction(act: string, g: LibGame) {
  const close = () => set({ gameOpen: false })
  if (act === "russify" || act === "reapply") {
    close()
    await detectGame(g.path)
    showPage("main")
    if (act === "reapply") {
      set({ reuseNext: true })
      notify("Нажмите «Русифицировать» — готовые строки возьмутся из памяти")
    }
  } else if (act === "safe_on" || act === "safe_off") {
    const on = act === "safe_on"
    const r = await api().safe_mode_set(g.path, on)
    if (!r.ok) return notify(r.error, true)
    close()
    await detectGame(g.path)
    showPage("main")
    set({ reuseNext: true })
    notify(
      on
        ? "Безопасный режим включён. Нажмите «Русифицировать» — перевод встанет заново из памяти, без нового перевода"
        : "Безопасный режим выключен. Нажмите «Русифицировать» — перевод встанет заново из памяти"
    )
  } else if (act === "play") {
    const r = await api().play_game(g.path, g.appid || "")
    if (!r.ok) notify(r.error, true)
    else notify("Запускаю «" + g.title + "»…")
  } else if (act === "export") {
    close()
    await detectGame(g.path, true)
    openExport()
  } else if (act === "restore") {
    restoreGame(g.path)
  } else if (act === "folder") {
    api().open_folder(g.path)
  } else if (act === "shortcut") {
    const r = await api().desktop_shortcut(g.path)
    notify(r.ok ? "Ярлык «" + r.name + "» создан на рабочем столе" : r.error, !r.ok)
  } else if (act === "coverage") {
    close()
    openCoverage(g)
  } else if (act === "trreport") {
    const r = await api().translation_report(g.path)
    if (!r || !r.ok) notify((r && r.error) || "Не получилось собрать отчёт", true)
    else await copyText(r.text || "", "Отчёт о переводе скопирован — вставьте его в чат")
  } else if (act === "table") {
    const r = await api().table_export(g.path)
    if (!r || !r.ok) notify((r && r.error) || "Таблица не выгружена", true)
    else
      notify(
        `Таблица перевода (${r.rows} строк) и словарь терминов (${r.terms}) — в папке ${parentDir(r.table || "")}. Открываются в Excel`
      )
  } else if (act === "tableimport") {
    const r = await api().table_import(g.path)
    if (!r || r.cancelled) return
    if (!r.ok) notify(r.error || "Таблица не загружена", true)
    else
      notify(
        r.terms
          ? `Термины загружены: ${r.terms}. Нажмите «Русифицировать» — они заменятся во всём переводе`
          : `Исправлено строк: ${r.translations}` +
              (r.broken ? ` (пропущено с потерянной разметкой: ${r.broken})` : "") +
              ". Нажмите «Русифицировать» — исправления лягут в игру"
      )
  } else if (act === "live") {
    close()
    showPage("live")
  } else if (act === "hide") {
    await api().library_hide(g.path)
    upsertGame({ ...g, hidden: true })
    close()
    notify("Игра скрыта — вернуть её можно во вкладке «Скрытые»")
  } else if (act === "unhide") {
    await api().library_unhide(g.path)
    upsertGame({ ...g, hidden: false })
    close()
    notify("«" + g.title + "» снова в списке")
  } else if (act === "forget") {
    await api().library_forget(g.path)
    patchLib({ games: get().lib.games.filter((x) => !samePath(x.path, g.path)) })
    close()
    notify("Папка убрана из программы")
  } else if (act === "cover" || act === "cover_reset") {
    const r = await api().library_cover(g.path, act === "cover_reset")
    if (!r.ok) {
      if (r.error) notify(r.error, true)
      return
    }
    await loadLibrary(false) // обычная обложка (Steam или заглушка) — из списка
    openGame(
      get().lib.games.find((x) => samePath(x.path, g.path)),
      true
    )
  }
}

/* ---------------- живой перевод ---------------- */

function startLivePolling() {
  refreshLive()
  if (liveTimer) clearInterval(liveTimer)
  liveTimer = setInterval(refreshLive, 1500)
}

function stopLivePolling() {
  if (liveTimer) clearInterval(liveTimer)
  liveTimer = null
}

export async function refreshLive() {
  const st = await api().overlay_status()
  set({ liveSt: st })
}

export async function toggleLive() {
  const on = !!get().liveSt?.running
  const r = on ? await api().overlay_stop() : await api().overlay_start()
  if (!r.ok) return notify(r.error, true)
  set({ liveSwitching: on ? "off" : "on" })
  setTimeout(() => {
    set({ liveSwitching: null })
    refreshLive()
  }, 900)
}

export async function liveCmd(cmd: string) {
  const r = await api().overlay_cmd(cmd)
  if (!r.ok) notify(r.error || "Живой перевод не запущен", true)
  else if (cmd.startsWith("mark?list=never")) notify("Эта игра больше не будет переводиться")
  else if (cmd.startsWith("mark")) notify("Окно будет переводиться — вернитесь в игру")
  else if (cmd === "now") notify("Переведу, как только вернётесь в игру")
  refreshLive()
}

function patchLiveSettings(patch: Record<string, unknown>) {
  const st = get().liveSt
  if (st && st.settings) set({ liveSt: { ...st, settings: { ...st.settings, ...patch } } })
}

export async function setLiveMode(mode: string) {
  await api().overlay_settings({ live_mode: mode })
  patchLiveSettings({ live_mode: mode })
}

const liveTimers: Record<string, ReturnType<typeof setTimeout>> = {}
export function setLiveRange(key: "live_font_scale" | "live_opacity", value: number) {
  patchLiveSettings({ [key]: value })
  clearTimeout(liveTimers[key])
  liveTimers[key] = setTimeout(() => api().overlay_settings({ [key]: value }), 250)
}

export async function setLiveDeep(on: boolean) {
  await api().overlay_settings({ live_deep: on })
  patchLiveSettings({ live_deep: on })
}

export async function setLiveAutostart(on: boolean) {
  const st = get().liveSt
  if (st) set({ liveSt: { ...st, autostart: on } })
  const r = await api().overlay_autostart(on)
  if (!r.ok) {
    notify(r.error, true)
    const cur = get().liveSt
    if (cur) set({ liveSt: { ...cur, autostart: !on } })
  }
}

export async function installOcr() {
  const r = await api().overlay_install_ocr()
  notify(
    r.ok
      ? "Идёт установка в окне PowerShell — дождитесь «Готово» и нажмите «Проверить снова»"
      : r.error,
    !r.ok
  )
}

export async function retryOcr() {
  set({ ocrRestarting: true })
  await api().overlay_restart()
  setTimeout(() => {
    set({ ocrRestarting: false })
    refreshLive()
  }, 2500)
}

export async function removeLiveListItem(key: "live_always" | "live_never", path: string) {
  const cfg = get().liveSt?.settings || {}
  const next = ((cfg[key] as string[]) || []).filter((p) => p !== path)
  await api().overlay_settings({ [key]: next })
  patchLiveSettings({ [key]: next })
}

/* ---------------- установка архива ---------------- */

export async function openImport(path: string) {
  const r = await api().import_open(path || "")
  if (!r.ok) {
    if (r.error) notify(r.error, true)
    return
  }
  set({
    imp: {
      open: true,
      path: r.path,
      game: r.game || "",
      title: r.title,
      engine: r.engine,
      total: r.total,
      translated: r.translated,
      translator: r.translator,
      created: r.created,
      check: {
        ok: !!r.game,
        exact: !!r.exact,
        text: r.game ? r.check : "Нажмите «Изменить…» и выберите папку игры (где её .exe).",
      },
      progress: null,
      msgs: [],
      done: false,
    },
  })
}

function patchImp(patch: Partial<ImportState>) {
  const imp = get().imp
  if (imp) set({ imp: { ...imp, ...patch } })
}

export function closeImport() {
  patchImp({ open: false })
}

export async function pickImportGame() {
  const d = await api().pick_folder()
  const imp = get().imp
  if (!d || !imp) return
  patchImp({ game: d })
  const r = await api().import_check(imp.path, d)
  patchImp({ check: { ok: !!r.ok, exact: !!r.exact, text: r.message || r.error || "" } })
}

export async function runImport() {
  const imp = get().imp
  if (!imp || !imp.game) return
  const r = await api().import_install(imp.path, imp.game)
  if (!r.ok) return notify(r.error, true)
  set({ busy: true })
  patchImp({ progress: { fraction: null, text: "Установка…" }, msgs: [] })
}

function onImportProgress(ev: BackendEvent) {
  const imp = get().imp
  if (!imp) return
  patchImp({
    progress: {
      fraction: ev.fraction != null ? ev.fraction : (imp.progress?.fraction ?? null),
      text: ev.message || "",
    },
  })
}

function onImportDone(ev: BackendEvent) {
  set({ busy: false })
  if (!get().imp) return
  patchImp({ open: true, progress: null })
  if (!ev.ok) {
    patchImp({ msgs: [{ kind: "e", text: ev.error }] })
    return
  }
  const status = ev.partial ? "Русификатор установлен с ограничениями" : "Русификатор установлен"
  patchImp({
    done: true,
    msgs: [
      { kind: ev.partial ? "w" : "ok", text: status },
      ...((ev.notes || []) as string[]).map((m) => ({ kind: "w" as MsgKind, text: m })),
    ],
  })
  notify(status)
  // игра с установленным архивом становится выбранной и на главной — там сразу есть «Откатить»
  const g = get().game
  if (!g || !samePath(g.path, ev.game) || !g.russified) detectGame(ev.game, true)
}

/* ---------------- архив-русификатор ---------------- */

export async function openExport() {
  let g = get().game
  if (!g) return
  if (!g.can_export) {
    await detectGame(g.path, true)
    g = get().game
    if (!g || !g.can_export) return notify((g && g.export_reason) || "Сначала русифицируйте игру.", true)
  }
  const d = await api().export_defaults()
  set({
    exp: {
      open: true,
      gameName: g.name,
      dir: d.dir,
      credit: d.credit,
      running: false,
      progress: null,
      done: null,
      msgs: [],
    },
  })
}

function patchExp(patch: Partial<ExportState>) {
  const exp = get().exp
  if (exp) set({ exp: { ...exp, ...patch } })
}

export function closeExport() {
  patchExp({ open: false })
}

export function setExportCredit(credit: boolean) {
  patchExp({ credit })
}

export async function pickExportDir() {
  const d = await api().pick_export_dir()
  if (d) patchExp({ dir: d })
}

export async function runExport() {
  const exp = get().exp
  const g = get().game
  if (!exp || !g) return
  const r = await api().export_package(g.path, exp.dir, exp.credit)
  if (!r.ok) return notify(r.error, true)
  set({ busy: true })
  patchExp({ running: true, progress: { fraction: null, text: "Подготовка…" }, done: null, msgs: [] })
}

function onExportProgress(ev: BackendEvent) {
  patchExp({ progress: { fraction: ev.fraction != null ? ev.fraction : null, text: ev.message || "" } })
}

function onExportDone(ev: BackendEvent) {
  set({ busy: false })
  // окно могли закрыть, пока шла сборка — результат важен
  patchExp({ open: true, progress: null, running: false })
  if (!ev.ok) {
    patchExp({ msgs: [{ kind: "e", text: ev.error }] })
    return
  }
  patchExp({
    done: { name: ev.name, meta: `${size(ev.size)} · сохранён в ${parentDir(ev.path)}`, path: ev.path },
    msgs: ((ev.notes || []) as string[]).map((m) => ({ kind: "w" as MsgKind, text: m })),
  })
  notify("Архив-русификатор готов")
}

/* ---------------- помощь ---------------- */

/* Linux и Steam Deck: новая версия ставится установщиком, программа закрывается и открывается уже новой. */
export async function updateNow() {
  const u = get().update
  if (!u?.one_click) {
    if (u?.url) api().open_url(u.url)
    return
  }
  const yes = await confirmBox(
    `Обновить до версии ${u.version}?`,
    "Программа скачает новую версию, закроется и откроется уже обновлённой. Переводы, модели и настройки останутся.",
    "Обновить"
  )
  if (!yes) return
  notify("Скачиваю обновление…")
  const r = await api().update_now()
  if (!r.ok) notify(r.error, true)
}

/* Steam Deck: программа в библиотеке Steam — чтобы запускать её из игрового режима. */
export async function addToSteam() {
  const yes = await confirmBox(
    "Добавить в библиотеку Steam?",
    "Steam закроется на несколько секунд и откроется снова — иначе он не увидит новый ярлык. «Русификатор игр» появится среди сторонних игр, его можно будет запускать из игрового режима.",
    "Добавить"
  )
  if (!yes) return
  notify("Добавляю в Steam…")
  const r = await api().add_to_steam()
  if (r.ok) notify("Готово: «Русификатор игр» есть в библиотеке Steam")
  else notify(r.error, true)
}

export function setHelp(open: boolean) {
  set({ helpOpen: open })
}

/* Нейросеть не запустилась / видеокарту не видно: окно советов. Ошибки движка нейросети узнаются по
   тексту — так их пишет Python (local_llm), и в журнале русификации, и в живом переводе. */
const GPU_TROUBLE = /нейросеть не (запустилась|запускается|успела загрузиться)|нейросеть (падает|упала)|видеокарт[уаы] не (найдена|удалось)|llama-server/i

export function isGpuTrouble(text: string | undefined | null) {
  return !!text && GPU_TROUBLE.test(text)
}

export async function openGpuHelp() {
  set({ gpuHelp: { open: true, info: null, checking: false, checked: "" } })
  try {
    const info = await api().gpu_help()
    const g = get().gpuHelp
    if (g) set({ gpuHelp: { ...g, info } })
  } catch {
    /* окно покажет общие советы */
  }
}

export function closeGpuHelp() {
  const g = get().gpuHelp
  if (g) set({ gpuHelp: { ...g, open: false } })
}

/* «Проверить снова»: заново опросить видеокарты (после обновления драйвера — без перезапуска программы). */
export async function recheckGpu() {
  const g = get().gpuHelp
  if (!g) return
  set({ gpuHelp: { ...g, checking: true, checked: "" } })
  try {
    const [info, hw] = await Promise.all([api().gpu_help(), api().hardware()])
    set({ hw })
    const names = (info.gpus || []).map((x) => x.name).join(", ")
    const checked = names
      ? `Нейросеть видит: ${names}`
      : info.gpu_error
        ? `Видеокарту опросить не удалось: ${info.gpu_error}`
        : "Нейросеть по-прежнему не видит видеокарту"
    const cur = get().gpuHelp
    if (cur) set({ gpuHelp: { ...cur, info, checking: false, checked } })
  } catch (err) {
    const cur = get().gpuHelp
    if (cur) set({ gpuHelp: { ...cur, checking: false, checked: "Проверка не удалась: " + err } })
  }
}

/* Отчёт об ошибке: Python собирает markdown (версия, система, игра, хвост журнала — без ключей
   и личных путей), здесь он только кладётся в буфер обмена. */
export async function copyReport() {
  try {
    const r = await api().bug_report()
    if (!r || !r.ok) {
      notify((r && r.error) || "Не получилось собрать отчёт — откройте журнал в папке данных", true)
      return
    }
    await copyText(r.text || "", "Отчёт скопирован — вставьте его в сообщение на GitHub или в Telegram")
  } catch (err) {
    notify("Не получилось собрать отчёт: " + err, true)
  }
}

/* ---------------- полнота перевода (Unity) ---------------- */

export async function openCoverage(g: LibGame) {
  set({
    cov: {
      open: true,
      game: g,
      report: null,
      missed: 0,
      loaded: false,
      running: false,
      progress: null,
      error: "",
      file: "",
    },
  })
  const r = await api().coverage_last(g.path)
  patchCov({ report: r.report, missed: r.missed, loaded: true, file: r.report?.file || "" })
}

function patchCov(patch: Partial<CoverageState>) {
  const cov = get().cov
  if (cov) set({ cov: { ...cov, ...patch } })
}

export function closeCoverage() {
  patchCov({ open: false })
}

export async function runCoverage() {
  const cov = get().cov
  if (!cov) return
  const r = await api().coverage_check(cov.game.path)
  if (!r.ok) return notify(r.error, true)
  patchCov({ running: true, error: "", progress: { fraction: null, text: "Читаю файлы игры…" } })
}

function onCoverageProgress(ev: BackendEvent) {
  patchCov({ progress: { fraction: ev.fraction != null ? ev.fraction : null, text: ev.message || "" } })
}

function onCoverageDone(ev: BackendEvent) {
  if (!get().cov) return
  patchCov({ progress: null, running: false, open: true })
  if (!ev.ok) {
    patchCov({ error: ev.error })
    return
  }
  patchCov({
    error: "",
    report: ev.report,
    missed: ev.report ? ev.report.total : 0,
    file: ev.report?.file || get().cov?.file || "",
    loaded: true,
  })
}
