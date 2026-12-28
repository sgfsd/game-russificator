import { Toaster as Sonner, type ToasterProps } from "sonner"
import { CheckCircleIcon, InfoIcon, WarningIcon, XCircleIcon, SpinnerIcon } from "@phosphor-icons/react"

const Toaster = ({ ...props }: ToasterProps) => {
  return (
    <Sonner
      theme="dark"
      className="toaster group"
      icons={{
        success: <CheckCircleIcon className="size-4" />,
        info: <InfoIcon className="size-4" />,
        warning: <WarningIcon className="size-4" />,
        error: <XCircleIcon className="size-4" />,
        loading: <SpinnerIcon className="size-4 animate-spin" />,
      }}
      style={
        {
          "--normal-bg": "#0d0d10",
          "--normal-text": "var(--popover-foreground)",
          "--normal-border": "rgb(255 255 255 / 0.12)",
          "--error-bg": "#160b0c",
          "--error-text": "#f2b8ba",
          "--error-border": "rgb(229 72 77 / 0.45)",
          "--border-radius": "0px",
        } as React.CSSProperties
      }
      toastOptions={{
        classNames: {
          toast: "cn-toast !font-sans !text-[13px] !leading-[1.45]",
        },
      }}
      {...props}
    />
  )
}

export { Toaster }
