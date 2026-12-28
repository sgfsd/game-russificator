import { CpuIcon, DatabaseIcon, DownloadSimpleIcon, FolderIcon, FolderOpenIcon, LightningIcon, TranslateIcon, TrashIcon, XIcon } from "@phosphor-icons/react"

import { Button } from "@/components/ui/button"
import { Spinner } from "@/components/ui/spinner"
import { PageHeader, Panel, Wrap, PathText } from "@/components/hud"
import { api } from "@/lib/api"
import { gbNum, size } from "@/lib/format"
import { clearMemory, deleteModel, getModel, useApp } from "@/lib/store"
import { cn } from "@/lib/utils"

export function ModelsPage() {
  const models = useApp((s) => s.models)
  const busy = useApp((s) => s.busy)
  const dlText = useApp((s) => s.modelsDlText)
  const installed = models?.items.filter((m) => m.installed) || []
  const total = installed.reduce((a, m) => a + (m.bytes || 0), 0)

  return (
    <Wrap className="pb-6">
      <PageHeader
        kicker="переводчики и нейросети на этом ПК"
        title="Модели"
        aside={
          models ? (
            <div className="flex rounded-lg shadow-[inset_0_0_0_1px_var(--hairline)]">
              <div className="flex flex-col gap-1 px-4 py-2.5">
                <span className="hud-label">скачано</span>
                <span className="hud-num text-[20px] text-foreground">{installed.length}</span>
              </div>
              <div className="flex flex-col gap-1 border-l border-hairline px-4 py-2.5">
                <span className="hud-label">на диске</span>
                <span className="hud-num text-[20px] text-foreground">{size(total + (models.memory_bytes || 0))}</span>
              </div>
            </div>
          ) : null
        }
      >
        Скачанные переводчики и нейросети. Всё хранится в папке данных программы — её можно перенести в настройках.
      </PageHeader>

      <Panel index="01" title="Переводчики и нейросети" state="done" flush>
        {!models && (
          <div className="flex items-center gap-2 px-4 py-4 text-[12.5px] text-faint">
            <Spinner className="size-3.5" />
            Читаю папку данных…
          </div>
        )}
        {models?.items.map((m) => {
          const Icon = m.kind === "machine" ? TranslateIcon : m.kind === "runtime" ? LightningIcon : CpuIcon
          const state = m.installed
            ? `Скачана · ${size(m.bytes)}`
            : m.download_gb
              ? `Не скачана · ${gbNum(m.download_gb)} ГБ`
              : "Не скачана"
          return (
            <div key={m.kind + m.id} className="flex items-center gap-4 border-b border-hairline px-4 py-3 last:border-b-0">
              <div
                className={cn(
                  "grid size-9 shrink-0 place-items-center rounded-lg border",
                  m.installed ? "border-signal/40 text-signal" : "border-hairline text-faint"
                )}
              >
                <Icon className="size-[18px]" />
              </div>
              <div className="min-w-0 flex-1">
                <div className="text-[13.5px] font-medium">{m.title}</div>
                <div className="hud-num text-[11.5px] text-faint">{state}</div>
              </div>
              {m.installed ? (
                <Button variant="ghost" size="sm" disabled={busy} onClick={() => deleteModel(m.kind, m.id)}>
                  <TrashIcon />
                  Удалить
                </Button>
              ) : m.kind !== "runtime" ? (
                <Button variant="outline" size="sm" disabled={busy} onClick={() => getModel(m.kind, m.id)}>
                  <DownloadSimpleIcon />
                  Скачать
                </Button>
              ) : null}
            </div>
          )
        })}
        {busy && models && (
          <div className="flex items-center gap-3 border-t border-hairline bg-white/[0.02] px-4 py-3">
            <Spinner className="size-4 text-signal" />
            <div className="hud-num min-w-0 flex-1 truncate text-[12px] text-dim">{dlText || "Идёт загрузка…"}</div>
            <Button variant="ghost" size="sm" onClick={() => api().cancel_task()}>
              <XIcon />
              Отменить
            </Button>
          </div>
        )}
      </Panel>

      <Panel index="02" title="Хранилище" state="done" flush className="mt-4">
        <div className="flex items-center gap-4 border-b border-hairline px-4 py-3.5">
          <div className="grid size-9 shrink-0 place-items-center rounded-lg border border-hairline text-faint">
            <DatabaseIcon className="size-[18px]" />
          </div>
          <div className="min-w-0 flex-1">
            <div className="text-[13.5px] font-medium">Память переводов</div>
            <div className="text-[12.5px] text-faint">
              {(models?.memory_bytes ? `Занимает ${size(models.memory_bytes)}. ` : "") +
                "Уже переведённые строки — повторный запуск и другие игры не тратят на них время и деньги."}
            </div>
          </div>
          <Button variant="ghost" size="sm" onClick={clearMemory}>
            <TrashIcon />
            Очистить
          </Button>
        </div>
        <div className="flex items-center gap-4 px-4 py-3.5">
          <div className="grid size-9 shrink-0 place-items-center rounded-lg border border-hairline text-faint">
            <FolderIcon className="size-[18px]" />
          </div>
          <div className="min-w-0 flex-1">
            <div className="text-[13.5px] font-medium">Папка данных</div>
            <PathText>{models?.data_dir || ""}</PathText>
          </div>
          <Button variant="ghost" size="sm" onClick={() => api().open_data_folder()}>
            <FolderOpenIcon />
            Открыть
          </Button>
        </div>
      </Panel>
    </Wrap>
  )
}
