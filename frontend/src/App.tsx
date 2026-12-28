import { useEffect, useRef } from "react"
import { IconContext } from "@phosphor-icons/react"

import { TooltipProvider } from "@/components/ui/tooltip"
import { Toaster } from "@/components/ui/sonner"
import { Splash } from "@/components/scene/Splash"
import { Sidebar } from "@/components/Sidebar"
import { Topbar } from "@/components/Topbar"
import { Dialogs } from "@/dialogs/Dialogs"
import { useApp } from "@/lib/store"
import { RussifyPage } from "@/pages/Russify"
import { RunPage } from "@/pages/Run"
import { GamesPage } from "@/pages/Games"
import { LivePage } from "@/pages/Live"
import { ModelsPage } from "@/pages/Models"
import { SettingsPage } from "@/pages/Settings"

export function App() {
  const page = useApp((s) => s.page)
  const mode = useApp((s) => s.mode)
  const booted = useApp((s) => s.booted)
  const signal = page === "live" ? "live" : mode
  const scroller = useRef<HTMLDivElement>(null)

  useEffect(() => {
    document.documentElement.dataset.mode = signal
  }, [signal])

  useEffect(() => {
    scroller.current?.scrollTo({ top: 0 })
  }, [page])

  return (
    <IconContext.Provider value={{ weight: "regular" }}>
      <TooltipProvider delayDuration={350}>
        <Splash />
        <div className="flex h-full bg-carbon">
          <Sidebar />
          <main className="relative my-2 mr-2 flex min-w-0 flex-1 flex-col overflow-hidden rounded-xl bg-panel shadow-[inset_0_0_0_1px_var(--hairline)] @container/main">
            <Topbar />
            <div ref={scroller} className="relative min-h-0 flex-1 overflow-y-auto">
              <div key={page} className="flex min-h-full flex-col pb-10 motion-safe:animate-[page-enter_0.35s_var(--ease-out)_both]">
                {!booted ? (
                  <div className="hud-label grid h-[60vh] place-items-center">Запуск…</div>
                ) : page === "main" ? (
                  <RussifyPage />
                ) : page === "run" ? (
                  <RunPage />
                ) : page === "games" ? (
                  <GamesPage />
                ) : page === "live" ? (
                  <LivePage />
                ) : page === "models" ? (
                  <ModelsPage />
                ) : (
                  <SettingsPage />
                )}
              </div>
            </div>
          </main>
        </div>
        {booted && <Dialogs />}
        <Toaster position="bottom-right" />
      </TooltipProvider>
    </IconContext.Provider>
  )
}
