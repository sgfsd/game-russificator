/* Связь с Python: window.pywebview.api (методы класса Api в russificator/ui/app.py).
   Каждый вызов — Promise; ошибки моста не должны ронять интерфейс. */

import type {
  CoverageReport,
  Detected,
  GpuHelpInfo,
  Hardware,
  Init,
  LibGame,
  MachineInfo,
  ModelsOverview,
  Ok,
  OverlayStatus,
  UpdateInfo,
} from "./types"

/* eslint-disable @typescript-eslint/no-explicit-any */
export interface Api {
  init(): Promise<Init>
  hardware(): Promise<Hardware>
  gpu_help(): Promise<GpuHelpInfo>
  open_system(what: "graphics" | "devices"): Promise<Ok>
  add_to_steam(): Promise<Ok & { users?: number }>
  bug_report(): Promise<Ok & { text?: string }>
  save_settings(partial: Record<string, unknown>): Promise<Ok>
  set_api_key(provider: string, key: string, remember: boolean): Promise<{ saved: boolean }>
  list_models(provider: string, baseUrl: string, key: string): Promise<Ok & { models: string[] }>
  test_cloud(provider: string, baseUrl: string, model: string, key: string): Promise<Ok & { sample?: string }>
  pick_folder(): Promise<string | null>
  pick_file(kind: string): Promise<string | null>
  open_url(url: string): Promise<void>
  open_folder(path: string): Promise<void>
  open_data_folder(): Promise<void>
  detect(path: string): Promise<Detected>
  download_machine(): Promise<Ok>
  machine_info(): Promise<MachineInfo>
  download_local(presetId: string): Promise<Ok>
  import_local_model(presetId: string): Promise<Ok>
  open_download_log(): Promise<void>
  cancel_task(): Promise<void>
  models_overview(): Promise<ModelsOverview>
  delete_model(kind: string, id: string): Promise<Ok>
  clear_memory(): Promise<Ok>
  progress_check(options: Record<string, unknown>): Promise<any>
  start(options: Record<string, unknown>): Promise<Ok>
  preview(options: Record<string, unknown>): Promise<Ok>
  check_update(force: boolean): Promise<UpdateInfo>
  update_now(): Promise<Ok & { log?: string }>
  overlay_status(): Promise<OverlayStatus>
  overlay_start(quiet?: boolean): Promise<Ok>
  overlay_stop(): Promise<Ok>
  overlay_cmd(cmd: string): Promise<Ok>
  overlay_settings(partial: Record<string, unknown>): Promise<Ok>
  overlay_autostart(on: boolean): Promise<Ok>
  overlay_install_ocr(): Promise<Ok>
  overlay_restart(): Promise<Ok>
  library(refresh: boolean): Promise<{ games: LibGame[]; scanned_at?: number; scanning?: boolean }>
  library_status(path: string): Promise<Ok>
  safe_mode_set(path: string, on: boolean): Promise<Ok>
  library_add(path: string): Promise<Ok & { game?: LibGame }>
  library_forget(path: string): Promise<Ok>
  library_hide(path: string): Promise<Ok>
  library_unhide(path: string): Promise<Ok>
  library_cover(path: string, reset: boolean): Promise<Ok>
  library_folders(): Promise<string[]>
  library_add_folder(): Promise<Ok>
  library_remove_folder(path: string): Promise<Ok>
  game_cover(appid: string): Promise<string>
  play_game(path: string, appid: string): Promise<Ok>
  import_open(path: string): Promise<any>
  import_check(pkg: string, game: string): Promise<any>
  import_install(pkg: string, game: string): Promise<Ok>
  export_defaults(): Promise<{ dir: string; credit: boolean }>
  pick_export_dir(): Promise<string | null>
  export_package(path: string, outDir: string, credit: boolean): Promise<Ok>
  reveal(path: string): Promise<void>
  desktop_shortcut(path: string): Promise<Ok & { name?: string }>
  translation_report(path: string): Promise<Ok & { text?: string }>
  table_export(path: string): Promise<Ok & { rows?: number; terms?: number; table?: string }>
  table_import(path: string): Promise<any>
  coverage_last(path: string): Promise<{ report: CoverageReport | null; missed: number }>
  coverage_check(path: string): Promise<Ok>
  open_file(path: string): Promise<void>
  restore(path: string): Promise<Ok & { notes?: string[] }>
}
/* eslint-enable @typescript-eslint/no-explicit-any */

declare global {
  interface Window {
    pywebview?: { api: Api }
    onBackendEvent?: (event: { type: string; [key: string]: unknown }) => void
  }
}

export function api(): Api {
  return window.pywebview!.api
}

/** Окно pywebview готово отвечать: методы Api привязаны к window.pywebview.api. */
export function whenReady(): Promise<void> {
  const ready = () => typeof window.pywebview?.api?.init === "function"
  if (ready()) return Promise.resolve()
  return new Promise((resolve) => {
    const done = () => {
      if (!ready()) return
      window.removeEventListener("pywebviewready", done)
      clearInterval(timer)
      resolve()
    }
    window.addEventListener("pywebviewready", done)
    const timer = setInterval(done, 200)
  })
}
