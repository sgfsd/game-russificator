import { StrictMode } from "react"
import { createRoot } from "react-dom/client"

import "./index.css"
import { App } from "./App"
import { whenReady } from "@/lib/api"
import { boot, handleBackendEvent } from "@/lib/store"
import type { BackendEvent } from "@/lib/types"

// События Python могут прийти раньше, чем окно готово, — копим и отдаём по порядку.
const early: BackendEvent[] = []
let live = false
window.onBackendEvent = (ev) => {
  if (live) handleBackendEvent(ev as BackendEvent)
  else early.push(ev as BackendEvent)
}

async function start() {
  if (import.meta.env.DEV && !window.pywebview) {
    const { installMock } = await import("./dev/mock")
    installMock()
  }
  await whenReady()
  live = true
  early.splice(0).forEach(handleBackendEvent)
  await boot()
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>
)

start()
