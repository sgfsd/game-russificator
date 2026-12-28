import type { ReactElement, ReactNode } from "react"

import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip"
import { cn } from "@/lib/utils"

/** Подсказка, которая видна и у неактивной кнопки — там она важнее всего («почему нельзя»). */
export function Tip({ text, children, side = "top" }: { text?: ReactNode; children: ReactElement; side?: "top" | "bottom" | "left" | "right" }) {
  if (!text) return children
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <span className="inline-flex" tabIndex={-1}>
          {children}
        </span>
      </TooltipTrigger>
      <TooltipContent side={side} className="max-w-[300px] text-[12.5px] leading-[1.45] text-pretty">
        {text}
      </TooltipContent>
    </Tooltip>
  )
}

export function Hint({ children, className }: { children: ReactNode; className?: string }) {
  return <p className={cn("max-w-[78ch] text-[13px] leading-[1.6] text-pretty text-faint", className)}>{children}</p>
}

export function TextLink({ children, onClick, className }: { children: ReactNode; onClick: () => void; className?: string }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={cn(
        "text-dim underline decoration-white/25 underline-offset-[3px] transition-colors hover:text-foreground hover:decoration-white/60",
        className
      )}
    >
      {children}
    </button>
  )
}

/** Шкала качества: пять точек. */
export function Quality({ value, color = "var(--dim)", label }: { value: number; color?: string; label: string }) {
  return (
    <span className="inline-flex items-center gap-2">
      <span className="inline-flex gap-1">
        {[0, 1, 2, 3, 4].map((i) => (
          <span key={i} className="size-1.5 rounded-full" style={{ background: i < value ? color : "var(--hairline)" }} />
        ))}
      </span>
      <span className="font-mono text-[12px] text-faint">{label}</span>
    </span>
  )
}
