/* Общие детали: заголовок страницы, разделы с номером, сообщения, индикаторы, крупные цифры. */

import type { ReactNode } from "react"
import {
  CheckCircleIcon,
  InfoIcon,
  MagnifyingGlassIcon,
  WarningIcon,
  XCircleIcon,
} from "@phosphor-icons/react"

import { cn } from "@/lib/utils"
import type { MsgKind } from "@/lib/store"

export function PageHeader({
  kicker,
  title,
  children,
  aside,
}: {
  kicker: ReactNode
  title: ReactNode
  children?: ReactNode
  aside?: ReactNode
}) {
  return (
    <header className="flex items-end justify-between gap-6 pt-9 pb-7">
      <div className="min-w-0">
        <div className="hud-label flex items-center gap-2 text-dim">
          <span className="inline-block size-1.5 rounded-full bg-signal" />
          {kicker}
        </div>
        <h1 className="mt-3 text-[44px] leading-[48px] font-normal tracking-[-0.02em] text-balance text-foreground">{title}</h1>
        {children && <p className="mt-2 max-w-[68ch] text-[16px] leading-6 text-pretty text-dim">{children}</p>}
      </div>
      {aside && <div className="shrink-0 pb-1">{aside}</div>}
    </header>
  )
}

/** Раздел: номер и заголовок над рамкой, справа — пояснение. */
export function Panel({
  index,
  title,
  meta,
  state,
  className,
  bodyClassName,
  children,
  flush,
}: {
  index?: string
  title?: ReactNode
  meta?: ReactNode
  /** warn — у заголовка жёлтая точка */
  state?: "done" | "todo" | "warn"
  className?: string
  bodyClassName?: string
  children?: ReactNode
  flush?: boolean
}) {
  return (
    <section className={cn("relative", title != null && "pt-5", className)}>
      {title != null && (
        <div className="mb-3 flex items-baseline gap-3">
          {index && <span className="hud-num text-[12px] text-iron">{index}</span>}
          <h2 className="flex min-w-0 items-center gap-2 text-[20px] leading-6 font-normal text-foreground">
            {state === "warn" && <span className="inline-block size-1.5 shrink-0 rounded-full bg-warn" />}
            <span className="truncate">{title}</span>
          </h2>
          {meta != null && <div className="hud-label ml-auto flex shrink-0 items-center gap-2">{meta}</div>}
        </div>
      )}
      <div className={cn("rounded-lg shadow-[inset_0_0_0_1px_var(--hairline)]", !flush && "p-5", bodyClassName)}>{children}</div>
    </section>
  )
}

const MSG_ICON = {
  e: XCircleIcon,
  w: WarningIcon,
  n: InfoIcon,
  ok: CheckCircleIcon,
} as const

export function Msg({
  kind,
  children,
  icon,
  className,
}: {
  kind: MsgKind
  children: ReactNode
  icon?: "search"
  className?: string
}) {
  const Icon = icon === "search" ? MagnifyingGlassIcon : MSG_ICON[kind]
  return (
    <div
      className={cn(
        "flex items-start gap-2.5 rounded-lg bg-white/[0.03] px-3 py-2.5 text-[13px] leading-[1.5]",
        kind === "e" && "text-[#f2b8ba] [&>svg]:text-destructive",
        kind === "w" && "text-[#ecd9b0] [&>svg]:text-warn",
        kind === "n" && "text-dim",
        kind === "ok" && "text-[#cdebb8] [&>svg]:text-ok",
        className
      )}
    >
      <Icon className="mt-[2px] size-4 shrink-0" />
      <div className="min-w-0 selectable">{children}</div>
    </div>
  )
}

export function StatusDot({ tone, className }: { tone: "ok" | "warn" | "off" | "signal" | "live"; className?: string }) {
  return (
    <span
      className={cn(
        "inline-block size-1.5 shrink-0 rounded-full",
        tone === "ok" && "bg-ok",
        tone === "warn" && "bg-warn",
        tone === "off" && "bg-white/20",
        tone === "signal" && "bg-signal",
        tone === "live" && "animate-[live-blink_2.4s_ease-in-out_infinite] bg-live",
        className
      )}
    />
  )
}

/** Полоса прогресса: число — доля, null — идёт, но сколько осталось, неизвестно. */
export function Meter({ fraction, className }: { fraction: number | null | undefined; className?: string }) {
  if (fraction == null)
    return <div className={cn("bar-indeterminate h-[2px] w-full overflow-hidden rounded-full bg-hairline", className)} />
  const pct = Math.max(0, Math.min(100, fraction * 100))
  return (
    <div className={cn("h-[2px] w-full overflow-hidden rounded-full bg-hairline", className)}>
      <div className="h-full rounded-full bg-signal transition-[width] duration-500 ease-out" style={{ width: pct + "%" }} />
    </div>
  )
}

export function ProgressBox({
  fraction,
  text,
  notes,
  className,
}: {
  fraction: number | null
  text?: string
  notes?: string[]
  className?: string
}) {
  return (
    <div className={cn("flex flex-col gap-2", className)}>
      <Meter fraction={fraction} />
      {text && <div className="hud-num text-[12px] text-dim">{text}</div>}
      {notes && notes.length > 0 && (
        <div className="flex flex-col gap-0.5 font-mono text-[12px] text-faint">
          {notes.map((n, i) => (
            <div key={i}>{n}</div>
          ))}
        </div>
      )}
    </div>
  )
}

export function Stat({ label, value, tone }: { label: string; value: ReactNode; tone?: "signal" | "warn" | "err" }) {
  return (
    <div className="flex min-w-0 flex-col gap-1 border-l border-hairline px-5 py-4 first:border-l-0">
      <div className="hud-label truncate">{label}</div>
      <div
        className={cn(
          "hud-num text-[32px] leading-9 font-normal tracking-[-0.02em]",
          tone === "signal" && "text-signal",
          tone === "warn" && "text-warn",
          tone === "err" && "text-destructive"
        )}
      >
        {value}
      </div>
    </div>
  )
}

/** Метка-плашка: движок, источник, состояние. */
export function Tag({
  children,
  tone = "plain",
  className,
}: {
  children: ReactNode
  tone?: "plain" | "signal" | "ok" | "warn" | "err" | "live"
  className?: string
}) {
  return (
    <span
      className={cn(
        "inline-flex h-6 shrink-0 items-center gap-1.5 rounded-md px-2 font-mono text-[12px] leading-none whitespace-nowrap shadow-[inset_0_0_0_1px_var(--hairline)] [&_svg]:size-3.5",
        tone === "plain" && "text-dim",
        tone === "signal" && "text-signal",
        tone === "ok" && "text-ok",
        tone === "warn" && "text-warn",
        tone === "err" && "text-[#f2a5a8]",
        tone === "live" && "text-live",
        className
      )}
    >
      {children}
    </span>
  )
}

export function PathText({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <div
      className={cn("selectable truncate font-mono text-[12px] text-faint", className)}
      title={typeof children === "string" ? children : undefined}
    >
      {children}
    </div>
  )
}

/** Строка настройки: подпись и пояснение слева, управление справа. */
export function SettingRow({
  title,
  desc,
  children,
  extra,
  className,
}: {
  title: ReactNode
  desc?: ReactNode
  children?: ReactNode
  extra?: ReactNode
  className?: string
}) {
  return (
    <div className={cn("flex items-center gap-6 border-b border-hairline px-5 py-4 last:border-b-0", className)}>
      <div className="min-w-0 flex-1">
        <div className="text-[14px] text-foreground">{title}</div>
        {desc && <div className="mt-0.5 text-[13px] leading-[1.5] text-pretty text-faint">{desc}</div>}
        {extra}
      </div>
      {children && <div className="flex shrink-0 items-center gap-2">{children}</div>}
    </div>
  )
}

/** Колонка содержимого страницы: та же, что у текста шапки-сцены. */
export function Wrap({ children, className }: { children: ReactNode; className?: string }) {
  return <div className={cn("mx-auto w-full max-w-[1120px] px-10", className)}>{children}</div>
}
