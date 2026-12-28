/* Что отдаёт Python (russificator/ui/app.py, класс Api) — только используемые поля. */

export type Mode = "machine" | "local" | "cloud"

export interface Provider {
  id: string
  title: string
  base_url: string
  model: string
  key_url: string
  note: string
  needs_key: boolean
  key_label?: string
}

export interface Preset {
  id: string
  title: string
  description: string
  size_gb: number
  min_ram_gb: number
  good_vram_gb: number
  installed: boolean
  partial: number
}

export interface Settings {
  mode?: string
  cloud_provider?: string
  cloud_base_url?: string
  cloud_model?: string
  local_model?: string
  local_gpu?: boolean
  game_dir?: string
  data_dir?: string
  font_path?: string
  threads?: number
  cloud_parallel?: number
  local_custom_model?: string
  check_updates?: boolean
  [key: string]: unknown
}

export interface Init {
  version: string
  settings: Settings
  saved_keys: Record<string, boolean>
  providers: Provider[]
  presets: Preset[]
  machine: MachineInfo
  ram_gb: number
  runtime_installed: boolean
  author: { telegram: string; url: string }
  issues_url: string
  data_dir: string
  migrated: string
  platform?: string
  steamdeck?: boolean
  frozen?: boolean
  in_steam?: boolean
}

export interface Hardware {
  ram_gb: number
  gpus?: { name: string; vram_gb: number }[]
  gpu_known?: boolean
  gpu_error?: string
  recommended: string | null
}

/* Машинный перевод: два переводчика — Hy-MT2 (нейросеть-переводчик, 33 языка) и OPUS-MT (мгновенный, с английского) */
export interface MachineInfo {
  installed: boolean
  size_mb: number
  download_mb: number
  engine: string
  choice: string
  hymt: { id: string; title: string; size_gb: number; installed: boolean; partial: number; runtime: boolean }
}

/* Окно советов «нейросеть не запускается / видеокарта не видна» (Api.gpu_help) */
export interface GpuHelpInfo {
  platform: string
  steamdeck: boolean
  exe: string
  log: string
  gpus: { name: string; vram_gb: number; free_gb?: number }[]
  gpu_error: string
  start_mode: string
  use_gpu: boolean
}

export interface Detected {
  ok: boolean
  error?: string
  name: string
  path: string
  engine: string
  russified?: boolean
  interrupted?: boolean
  intact?: boolean | null
  progress?: { done: number; total: number }
  notes?: string[]
  can_export?: boolean
  export_reason?: string
  moved_from?: string
  from_package?: boolean
  live?: number | boolean
  safe_mode?: boolean
  safe_supported?: boolean
}

export interface LibGame {
  path: string
  title: string
  appid?: string
  cover?: string
  cover_custom?: boolean
  engine?: string
  engine_title?: string
  supported?: boolean
  russified?: boolean
  interrupted?: boolean
  intact?: boolean | null
  safe_mode?: boolean
  hidden?: boolean
  sources?: string[]
  source?: string
  live?: number
  total?: number | null
  translated?: number | null
  translator?: string
  date?: string
  from_package?: boolean
}

export interface UpdateInfo {
  available: boolean
  version?: string
  current?: string
  url?: string
  error?: string
  /* Linux и Steam Deck: программа ставит новую версию сама (установщиком) */
  one_click?: boolean
}

export interface OverlayStatus {
  running?: boolean
  windows?: boolean
  paused?: boolean
  ocr?: { starting?: boolean; ok?: boolean; code?: string; name?: string; device?: string; error?: string }
  game?: { title: string; reason?: string; region?: unknown } | null
  last_game?: { title: string; reason?: string; region?: unknown } | null
  count?: number
  capture?: string
  capture_excluded?: boolean
  verify_ru?: boolean
  speed?: { ocr_ms?: number; translate_ms?: number; shown_ms?: number }
  deep?: { on?: boolean; found?: number }
  busy_hotkeys?: string[]
  hint?: string
  hint_title?: string
  candidate?: { title: string } | null
  translator?: { error?: string; mode?: string }
  settings?: {
    live_mode?: string
    live_font_scale?: number
    live_opacity?: number
    live_deep?: boolean
    live_always?: string[]
    live_never?: string[]
    [key: string]: unknown
  }
  autostart?: boolean
  recent?: { src: string; tr: string }[]
}

export interface ModelItem {
  kind: "machine" | "local" | "runtime" | string
  id: string
  title: string
  installed: boolean
  bytes: number
  download_gb?: number
}

export interface ModelsOverview {
  data_dir: string
  memory_bytes: number
  items: ModelItem[]
}

export interface CoverageReport {
  file?: string
  date?: string
  total: number
  items?: { kind: string; text: string; where?: string; note?: string }[]
  kinds?: Record<string, { title: string; about: string }>
  counts: Record<string, number>
}

export interface Ok {
  ok: boolean
  error?: string
  [key: string]: unknown
}

export type BackendEvent = { type: string; [key: string]: any } // eslint-disable-line @typescript-eslint/no-explicit-any
