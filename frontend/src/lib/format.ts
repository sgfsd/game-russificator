export const gb = (bytes: number) => (bytes / 1e9).toFixed(bytes > 1e10 ? 0 : 1).replace(".", ",") + " ГБ"
export const mb = (bytes: number) => Math.round(bytes / 1048576) + " МБ"
export const size = (bytes: number) => (bytes >= 1e9 ? gb(bytes) : mb(bytes))
export const gbNum = (value: number, digits = 1) => value.toFixed(digits).replace(".", ",")

export const num = (value: number | null | undefined) => (value ?? 0).toLocaleString("ru-RU")

export const fmtMs = (ms: number) =>
  ms < 1000 ? `${ms} мс` : `${(ms / 1000).toFixed(1).replace(".", ",")} с`

export const lowerFirst = (s?: string) => (s || "").replace(/^./, (c) => c.toLowerCase())

export const clock = () =>
  new Date().toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit", second: "2-digit" })

/* Одна и та же папка может прийти записанной по-разному (регистр, слэши, «\» в конце). */
export const pathKey = (p?: string) =>
  String(p || "").replace(/\//g, "\\").replace(/\\+$/, "").toLowerCase()
export const samePath = (a?: string, b?: string) => !!a && !!b && pathKey(a) === pathKey(b)

export const parentDir = (p: string) => p.replace(/[\\/][^\\/]*$/, "")

export function hue(s: string) {
  let h = 0
  for (const c of String(s)) h = (h * 31 + c.charCodeAt(0)) % 360
  return h
}

export function initials(t: string) {
  const words = String(t).replace(/[^\p{L}\p{N} ]/gu, " ").split(/\s+/).filter(Boolean)
  return ((words[0] || "?")[0] + (words[1] ? words[1][0] : "")).toUpperCase()
}

/** 1 игра, 2 игры, 5 игр */
export function plural(n: number, one: string, few: string, many: string) {
  const m10 = n % 10
  const m100 = n % 100
  if (m10 === 1 && m100 !== 11) return one
  if (m10 >= 2 && m10 <= 4 && (m100 < 12 || m100 > 14)) return few
  return many
}

export const pad2 = (n: number) => String(n).padStart(2, "0")
