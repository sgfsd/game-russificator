import { createHash } from "node:crypto"
import { readFileSync, readdirSync, statSync } from "node:fs"
import { join, relative, resolve, sep } from "node:path"
import tailwindcss from "@tailwindcss/vite"
import react from "@vitejs/plugin-react"
import { defineConfig, type Plugin } from "vite"

const here = import.meta.dirname

/* Отпечаток исходников интерфейса. Тест tests/test_ui_api.py считает его так же и падает, если
   интерфейс поменяли, а собрать забыли: в релиз не уйдёт прошлая сборка. Переводы строк — LF,
   чтобы отпечаток не зависел от git autocrlf. */
function sourcesHash() {
  const files: string[] = []
  const walk = (dir: string) => {
    for (const name of readdirSync(dir)) {
      const p = join(dir, name)
      if (statSync(p).isDirectory()) walk(p)
      else files.push(p)
    }
  }
  walk(join(here, "src"))
  for (const f of ["index.html", "package-lock.json", "vite.config.ts"]) files.push(join(here, f))
  const rel = (p: string) => relative(here, p).split(sep).join("/")
  files.sort((a, b) => (rel(a) < rel(b) ? -1 : rel(a) > rel(b) ? 1 : 0))
  const h = createHash("sha1")
  for (const f of files) {
    h.update(rel(f) + "\n")
    h.update(readFileSync(f, "utf8").replace(/\r\n/g, "\n"))
    h.update("\n")
  }
  return h.digest("hex")
}

const buildInfo: Plugin = {
  name: "russificator-build-info",
  apply: "build",
  generateBundle() {
    this.emitFile({
      type: "asset",
      fileName: "build-info.json",
      source: JSON.stringify({ sources: sourcesHash() }, null, 2) + "\n",
    })
  },
}

// Интерфейс программы: собирается в russificator/ui/web — оттуда его открывает окно pywebview
// (локальный http-сервер pywebview, поэтому пути относительные).
export default defineConfig({
  base: "./",
  plugins: [react(), tailwindcss(), buildInfo],
  resolve: {
    alias: {
      "@": resolve(here, "./src"),
    },
  },
  build: {
    outDir: resolve(here, "../russificator/ui/web"),
    emptyOutDir: true,
    assetsDir: "assets",
    // окно программы — Edge WebView2 (Chromium), без него программа не запускается
    target: "chrome111",
    chunkSizeWarningLimit: 1500,
  },
  server: {
    port: 5199,
    strictPort: true,
  },
})
