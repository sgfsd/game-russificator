import type { ReactNode } from "react"

import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog"
import { cn } from "@/lib/utils"

/* Окно в стиле панели пульта: полоса-заголовок, крупное название, тело с прокруткой, кнопки внизу. */
export function Shell({
  open,
  onClose,
  kicker,
  title,
  description,
  children,
  footer,
  width = 620,
  bodyClassName,
}: {
  open: boolean
  onClose: () => void
  kicker: string
  title: ReactNode
  description?: ReactNode
  children?: ReactNode
  footer?: ReactNode
  width?: number
  bodyClassName?: string
}) {
  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent
        className="gap-0 overflow-hidden rounded-xl border border-hairline bg-panel p-0 text-[14px] ring-0 sm:max-w-none"
        style={{ width: `min(${width}px, calc(100vw - 48px))` }}
      >
        <div className="flex h-10 items-center gap-2 border-b border-hairline px-5 pr-12">
          <span className="size-1.5 rounded-full bg-signal" />
          <span className="hud-label truncate">{kicker}</span>
        </div>
        <div className="px-5 pt-4">
          <DialogTitle className="text-[20px] leading-6 font-normal">{title}</DialogTitle>
          {description ? (
            <DialogDescription className="mt-1.5 text-[14px] leading-[1.55] text-pretty text-dim">{description}</DialogDescription>
          ) : (
            <DialogDescription className="sr-only">{kicker}</DialogDescription>
          )}
        </div>
        <div className={cn("max-h-[62vh] overflow-y-auto px-5 pt-4 pb-5", bodyClassName)}>{children}</div>
        {footer && <div className="flex flex-wrap justify-end gap-2 border-t border-hairline px-5 py-3">{footer}</div>}
      </DialogContent>
    </Dialog>
  )
}
