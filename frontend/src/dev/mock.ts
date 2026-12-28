/* Только для разработки в браузере (npm run dev): правдоподобный Python без Python.
   В сборку для программы не попадает. */

import type { Api } from "@/lib/api"
import type { LibGame } from "@/lib/types"

// ?fast — тестовая русификация быстрее (для записи ролика)
const SPEED = new URLSearchParams(location.search).has("fast") ? 0.4 : 1
const wait = (ms: number) => new Promise((r) => setTimeout(r, ms * SPEED))
const emit = (ev: Record<string, unknown>) => window.onBackendEvent?.(ev as { type: string })

const steam = (id: string) => `https://cdn.cloudflare.steamstatic.com/steam/apps/${id}/header.jpg`

const GAMES: LibGame[] = [
  { path: "D:\\Games\\Hollow Knight", title: "Hollow Knight", appid: "367520", cover: steam("367520"), engine: "unity", engine_title: "Unity", supported: true, russified: true, intact: true, sources: ["steam"], total: 18412, translated: 18390, translator: "OPUS-MT", date: "8 ноября 2026", live: 37 },
  { path: "D:\\Games\\Scarlet Hollow", title: "Scarlet Hollow", engine: "renpy", engine_title: "Ren'Py", supported: true, sources: ["steam"] },
  { path: "D:\\Games\\Disco Elysium", title: "Disco Elysium", appid: "632470", cover: steam("632470"), engine: "unity", engine_title: "Unity", supported: true, russified: true, intact: true, safe_mode: true, sources: ["gog"] },
  { path: "D:\\Games\\Cult of the Lamb", title: "Cult of the Lamb", appid: "1313140", cover: steam("1313140"), engine: "unity", engine_title: "Unity", supported: true, russified: true, intact: false, sources: ["steam"] },
  { path: "D:\\Games\\Hades", title: "Hades", appid: "1145360", cover: steam("1145360"), engine: "", engine_title: "Свой движок", supported: false, sources: ["steam"] },
  { path: "D:\\Games\\Stardew Valley", title: "Stardew Valley", appid: "413150", cover: steam("413150"), engine: "xna", engine_title: "MonoGame", supported: false, sources: ["steam"] },
  { path: "D:\\Games\\Celeste", title: "Celeste", appid: "504230", cover: steam("504230"), engine: "xna", engine_title: "FNA", supported: false, sources: ["steam", "itch"] },
  { path: "D:\\Games\\Slay the Spire", title: "Slay the Spire", appid: "646570", cover: steam("646570"), engine: "libgdx", engine_title: "libGDX", supported: false, sources: ["steam"] },
  { path: "D:\\Games\\Undertale", title: "Undertale", appid: "391540", cover: steam("391540"), engine: "gamemaker", engine_title: "GameMaker", supported: false, sources: ["steam"] },
  { path: "D:\\Games\\Deepest Sword", title: "Deepest Sword", engine: "unity", engine_title: "Unity", supported: true, russified: true, interrupted: true, sources: ["itch"] },
  { path: "D:\\Games\\Flowers and Deities", title: "Flowers and Deities", engine: "unity", engine_title: "Unity", supported: true, sources: ["manual"] },
  { path: "D:\\Games\\Legends of the Round Table", title: "Legends of the Round Table", appid: "3013400", cover: steam("3013400"), engine: "godot", engine_title: "Godot", supported: false, sources: ["steam"] },
]

let liveOn = false
let liveCount = 0
let cancel = false

const settings: Record<string, unknown> = {
  mode: "machine",
  cloud_provider: "deepseek",
  local_model: "",
  local_gpu: true,
  game_dir: "D:\\Games\\Scarlet Hollow",
  threads: 0,
  cloud_parallel: 4,
  check_updates: true,
  font_path: "",
  local_custom_model: "",
}

async function simulateRun() {
  cancel = false
  const total = 6240
  const stages: [string, string][] = [
    ["detect", "Определяю движок"],
    ["prepare", "Готовлю копию оригинальных файлов"],
    ["extract", "Извлекаю текст игры"],
    ["translator", "Запускаю машинный переводчик"],
  ]
  for (const [id, title] of stages) {
    emit({ type: "stage", id, title })
    await wait(700)
    emit({ type: "log", message: title + " — готово" })
    if (cancel) return finish(false, true)
  }
  emit({ type: "stage", id: "translate", title: "Перевод" })
  for (let done = 0; done <= total; done += 52) {
    if (cancel) return finish(false, true)
    emit({ type: "progress", done, total, message: `Переведено ${done.toLocaleString("ru-RU")} из ${total.toLocaleString("ru-RU")} строк · машинный` })
    if (done % 1300 === 0) emit({ type: "log", message: `Пакет ${done / 1300 + 1}: 1300 строк` })
    await wait(90)
  }
  emit({ type: "stage", id: "inject", title: "Встраиваю перевод в игру" })
  await wait(900)
  emit({ type: "log", level: "warning", message: "3 строки длиннее поля — текст ужат" })
  emit({ type: "stage", id: "font", title: "Добавляю кириллицу в шрифты игры" })
  await wait(800)
  finish(true, false)
}

function finish(success: boolean, cancelled: boolean) {
  emit({
    type: "run_finished",
    success,
    cancelled,
    injected: success,
    stats: { total: 6240, words: 48712, translated: 5910, memory: 318, failed: success ? 12 : 0 },
    found: "Диалоги Ren'Py, меню, 2 шрифта без кириллицы",
    instructions: success ? ["Запускайте игру как обычно — меню и диалоги уже на русском."] : [],
    warnings: success ? ["12 строк не перевелись — в них осталась разметка, они показываются на английском."] : [],
  })
}

export function installMock() {
  const api: Partial<Api> = {
    init: async () => ({
      version: "2.7.0",
      settings: { ...settings },
      saved_keys: { deepseek: true },
      providers: [
        { id: "deepseek", title: "DeepSeek", base_url: "https://api.deepseek.com/v1", model: "deepseek-chat", key_url: "https://platform.deepseek.com/api_keys", note: "Дёшево и качественно: русификация средней игры — меньше доллара.", needs_key: true },
        { id: "gigachat", title: "GigaChat (Сбер)", base_url: "https://api.giga.chat/v1", model: "GigaChat-2-Max", key_url: "https://developers.sber.ru/studio/workspaces/my-space/get/gigachat-api", note: "Российская нейросеть, работает без VPN, у физлиц есть бесплатный лимит токенов.", needs_key: true, key_label: "Ключ авторизации" },
        { id: "openrouter", title: "OpenRouter", base_url: "https://openrouter.ai/api/v1", model: "deepseek/deepseek-v4.1-flash", key_url: "https://openrouter.ai/keys", note: "Сотни моделей по одному ключу, есть бесплатные.", needs_key: true },
        { id: "gemini", title: "Google Gemini", base_url: "https://generativelanguage.googleapis.com/v1beta/openai", model: "gemini-3-flash", key_url: "https://aistudio.google.com/apikey", note: "Бесплатный тариф с ограничением частоты.", needs_key: true },
        { id: "openai", title: "OpenAI", base_url: "https://api.openai.com/v1", model: "gpt-6-luna", key_url: "https://platform.openai.com/api-keys", note: "", needs_key: true },
        { id: "anthropic", title: "Anthropic Claude", base_url: "https://api.anthropic.com/v1", model: "claude-haiku-4-5", key_url: "https://console.anthropic.com/", note: "", needs_key: true },
        { id: "mistral", title: "Mistral", base_url: "https://api.mistral.ai/v1", model: "mistral-small-latest", key_url: "https://console.mistral.ai/", note: "", needs_key: true },
        { id: "ollama", title: "Ollama (свой ПК)", base_url: "http://localhost:11434/v1", model: "", key_url: "https://ollama.com", note: "Ваша нейросеть на этом ПК через Ollama.", needs_key: false },
        { id: "lmstudio", title: "LM Studio (свой ПК)", base_url: "http://localhost:1234/v1", model: "", key_url: "https://lmstudio.ai", note: "Ваша нейросеть на этом ПК через LM Studio.", needs_key: false },
        { id: "custom", title: "Другой провайдер", base_url: "", model: "", key_url: "", note: "Любой сервис с API в стиле OpenAI.", needs_key: true },
      ],
      presets: [
        { id: "gemma4-e2b", title: "Gemma 4 E2B — лёгкая", description: "Быстрая, для ноутбуков и ПК с 8 ГБ ОЗУ. Качество — хорошее.", size_gb: 2.62, min_ram_gb: 6, good_vram_gb: 4, installed: false, partial: 0 },
        { id: "gemma4-e4b", title: "Gemma 4 E4B — оптимальная", description: "Баланс скорости и качества. Для ПК с 16 ГБ ОЗУ или видеокартой 6+ ГБ.", size_gb: 4.22, min_ram_gb: 10, good_vram_gb: 6, installed: true, partial: 0 },
        { id: "gemma4-12b", title: "Gemma 4 12B — лучшая", description: "Качество близко к облачным нейросетям. Нужна видеокарта 10+ ГБ (или 16+ ГБ ОЗУ и терпение).", size_gb: 6.98, min_ram_gb: 16, good_vram_gb: 10, installed: false, partial: 2.1e9 },
      ],
      machine: {
        installed: true,
        size_mb: 412,
        download_mb: 245,
        engine: "hymt2-1.8b",
        choice: "",
        hymt: { id: "hymt2-1.8b", title: "Hy-MT2 1.8B", size_gb: 1.13, installed: false, partial: 0, runtime: true },
      },
      ram_gb: 31.9,
      runtime_installed: true,
      author: { telegram: "TRAPYCHINO", url: "https://t.me/TRAPYCHINO" },
      issues_url: "https://github.com/sgfsd/game-russificator/issues",
      data_dir: "D:\\prikol\\pro\\russificator\\RussificatorData",
      migrated: "",
    }),
    hardware: async () => ({ ram_gb: 31.9, gpus: [{ name: "AMD Radeon RX 560", vram_gb: 4 }], gpu_known: true, recommended: "gemma4-e4b" }),
    save_settings: async (p) => {
      Object.assign(settings, p)
      return { ok: true }
    },
    set_api_key: async (_p, key, remember) => ({ saved: !!key && remember }),
    list_models: async () => {
      await wait(500)
      return { ok: true, models: ["deepseek-chat", "deepseek-reasoner", "deepseek-v4", "deepseek-v4-lite"] }
    },
    test_cloud: async () => {
      await wait(800)
      return { ok: true, sample: "Добро пожаловать, путник" }
    },
    pick_folder: async () => "D:\\Games\\Hollow Knight",
    pick_file: async () => null,
    open_url: async () => {},
    open_folder: async () => {},
    open_data_folder: async () => {},
    detect: async (path) => {
      const g = GAMES.find((x) => x.path === path) || GAMES[1]
      return {
        ok: true,
        name: g.title,
        path: g.path,
        engine: g.engine_title || "?",
        russified: g.russified,
        intact: g.intact,
        interrupted: g.interrupted,
        progress: g.russified ? undefined : { done: 2210, total: 6240 },
        notes: g.engine === "renpy" ? ["Игра на Ren'Py 8: перевод встроится как язык «Русский» в настройках игры."] : [],
        can_export: !!g.russified,
        export_reason: g.russified ? "" : "Сначала русифицируйте игру.",
      }
    },
    download_machine: async () => ({ ok: true }),
    machine_info: async () => ({
      installed: true,
      size_mb: 412,
      download_mb: 245,
      engine: "hymt2-1.8b",
      choice: "",
      hymt: { id: "hymt2-1.8b", title: "Hy-MT2 1.8B", size_gb: 1.13, installed: false, partial: 0, runtime: true },
    }),
    gpu_help: async () => ({
      platform: "win32",
      steamdeck: false,
      exe: "D:\RussificatorData\tools\llama.cpp\llama-server.exe",
      log: "D:\RussificatorData\logs\llama-server.log",
      gpus: [],
      gpu_error: "",
      start_mode: "",
      use_gpu: true,
    }),
    open_system: async () => ({ ok: true }),
    download_local: async (id) => {
      setTimeout(async () => {
        for (let f = 0; f <= 1; f += 0.05) {
          emit({ type: "download", task: "local:" + id, fraction: f, message: `Скачано ${(f * 4.2).toFixed(1)} из 4,2 ГБ · 38 МБ/с` })
          await wait(200)
        }
        emit({ type: "download", task: "local:" + id, error: "Сервер оборвал соединение", partial: 2.6e9, urls: ["https://huggingface.co/x/model.gguf", "https://hf-mirror.com/x/model.gguf"], log: "D:\\RussificatorData\\logs\\download.log" })
      }, 100)
      return { ok: true }
    },
    import_local_model: async () => ({ ok: false }),
    open_download_log: async () => {},
    cancel_task: async () => {
      cancel = true
    },
    models_overview: async () => ({
      data_dir: "D:\\prikol\\pro\\russificator\\RussificatorData",
      memory_bytes: 48_000_000,
      items: [
        { kind: "machine", id: "opus", title: "OPUS-MT en→ru (машинный перевод)", installed: true, bytes: 432_000_000 },
        { kind: "runtime", id: "llama", title: "llama.cpp (движок нейросети)", installed: true, bytes: 61_000_000 },
        { kind: "local", id: "gemma4-e2b", title: "Gemma 4 E2B — лёгкая", installed: false, bytes: 0, download_gb: 2.62 },
        { kind: "local", id: "gemma4-e4b", title: "Gemma 4 E4B — оптимальная", installed: true, bytes: 4_215_695_776 },
        { kind: "local", id: "gemma4-12b", title: "Gemma 4 12B — лучшая", installed: false, bytes: 0, download_gb: 6.98 },
      ],
    }),
    delete_model: async () => ({ ok: true }),
    clear_memory: async () => ({ ok: true }),
    progress_check: async () => ({ ask: false }),
    start: async () => {
      setTimeout(simulateRun, 50)
      return { ok: true }
    },
    preview: async () => {
      setTimeout(async () => {
        emit({ type: "preview_status", message: "Перевожу 20 строк…" })
        await wait(1200)
        emit({
          type: "preview_done",
          ok: true,
          translator: "Машинный перевод OPUS-MT",
          found: "Диалоги Ren'Py: 6 240 строк, меню: 312",
          pairs: [
            { source: "Are you sure you want to quit?", translation: "Вы уверены, что хотите выйти?" },
            { source: "The fog is getting thicker.", translation: "Туман становится гуще." },
            { source: "[Kyra] I told you, the mine is closed.", translation: "[Кайра] Я же говорила, шахта закрыта." },
            { source: "{i}Something moves in the dark.{/i}", translation: "{i}Что-то движется в темноте.{/i}" },
            { source: "Load", translation: "Загрузить" },
            { source: "%s gained %d coins", problem: "потеряна разметка %d" },
          ],
        })
      }, 200)
      return { ok: true }
    },
    check_update: async (force) => ({ available: !force, version: "2.7.1", current: "2.7.0", url: "https://github.com" }),
    overlay_status: async () => ({
      running: liveOn,
      windows: true,
      paused: false,
      ocr: { ok: true, name: "paddle", device: "процессор" },
      game: liveOn ? { title: "Hollow Knight", reason: "игра из «Моих игр»" } : null,
      last_game: null,
      count: liveOn ? (liveCount += 3) : 0,
      capture: "window",
      speed: { ocr_ms: 410, translate_ms: 180, shown_ms: 900 },
      deep: { on: true, found: 4 },
      busy_hotkeys: [],
      settings: { live_mode: "auto", live_font_scale: 1, live_opacity: 0.86, live_deep: true, live_always: ["D:\\Games\\Crawl\\Crawl.exe"], live_never: [] },
      autostart: false,
      recent: liveOn
        ? [
            { src: "Lifeblood Core", tr: "Ядро жизненной крови" },
            { src: "The Hive Knight awaits", tr: "Рыцарь Улья ждёт" },
            { src: "Geo collected", tr: "Собрано гео" },
            { src: "Rest at the bench?", tr: "Отдохнуть на скамейке?" },
          ]
        : [],
    }),
    overlay_start: async () => {
      liveOn = true
      return { ok: true }
    },
    overlay_stop: async () => {
      liveOn = false
      return { ok: true }
    },
    overlay_cmd: async () => ({ ok: true }),
    overlay_settings: async () => ({ ok: true }),
    overlay_autostart: async () => ({ ok: true }),
    overlay_install_ocr: async () => ({ ok: true }),
    overlay_restart: async () => ({ ok: true }),
    library: async () => ({ games: GAMES, scanned_at: Date.now() / 1000 - 3600, scanning: false }),
    library_status: async () => ({ ok: true }),
    safe_mode_set: async (path: string, on: boolean) => {
      const g = GAMES.find((x) => x.path === path)
      if (g) g.safe_mode = on
      return { ok: true, safe_mode: on }
    },
    library_add: async () => ({ ok: false }),
    library_forget: async () => ({ ok: true }),
    library_hide: async () => ({ ok: true }),
    library_unhide: async () => ({ ok: true }),
    library_cover: async () => ({ ok: false }),
    library_folders: async () => ["D:\\Games", "E:\\Старые игры"],
    library_add_folder: async () => ({ ok: true }),
    library_remove_folder: async () => ({ ok: true }),
    game_cover: async () => "",
    play_game: async () => ({ ok: true }),
    import_open: async () => ({ ok: true, path: "C:\\Users\\me\\Downloads\\Hollow Knight — русификатор.zip", game: "D:\\Games\\Hollow Knight", title: "Hollow Knight", engine: "Unity", total: 18412, translated: 18390, translator: "OPUS-MT", created: "8 ноября 2026", check: "Папка игры найдена — версия совпадает", exact: true }),
    import_check: async () => ({ ok: true, exact: false, message: "Версия игры другая — перевод встанет, но часть строк может остаться на английском" }),
    import_install: async () => ({ ok: true }),
    export_defaults: async () => ({ dir: "C:\\Users\\me\\Desktop", credit: true }),
    pick_export_dir: async () => null,
    export_package: async () => {
      setTimeout(async () => {
        for (let f = 0; f <= 1; f += 0.1) {
          emit({ type: "export", fraction: f, message: "Упаковываю файлы перевода…" })
          await wait(150)
        }
        emit({ type: "export_done", ok: true, name: "Scarlet Hollow — русификатор.zip", size: 31_400_000, path: "C:\\Users\\me\\Desktop\\Scarlet Hollow — русификатор.zip", notes: [] })
      }, 50)
      return { ok: true }
    },
    reveal: async () => {},
    desktop_shortcut: async () => ({ ok: true, name: "Hollow Knight на русском" }),
    translation_report: async () => ({ ok: true, text: "отчёт" }),
    table_export: async () => ({ ok: true, rows: 18412, terms: 214, table: "D:\\RussificatorData\\tables\\Hollow Knight.xlsx" }),
    table_import: async () => ({ cancelled: true }),
    coverage_last: async () => ({ report: null, missed: 37 }),
    coverage_check: async () => {
      setTimeout(async () => {
        await wait(1200)
        emit({
          type: "coverage_done",
          ok: true,
          report: {
            date: "9 ноября 2026",
            total: 3,
            file: "report.txt",
            counts: { code: 2, image: 1 },
            kinds: {
              code: { title: "В коде игры", about: "Строки зашиты в скрипты — переводятся на лету." },
              image: { title: "На картинках", about: "Текст нарисован на текстурах — их переводит живой перевод." },
            },
            items: [
              { kind: "code", text: "Lifeblood Core", where: "Assembly-CSharp.dll" },
              { kind: "code", text: "Geo collected", where: "Assembly-CSharp.dll" },
              { kind: "image", text: "THE HIVE", where: "sharedassets3.assets" },
            ],
          },
        })
      }, 50)
      return { ok: true }
    },
    open_file: async () => {},
    restore: async () => ({ ok: true, notes: ["Оригинальные файлы возвращены"] }),
    bug_report: async () => ({ ok: true, text: "отчёт об ошибке" }),
  }
  window.pywebview = { api: api as Api }
}
