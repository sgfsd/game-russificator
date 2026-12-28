import type { ReactNode } from "react"
import {
  ArrowsClockwiseIcon,
  CopyIcon,
  CpuIcon,
  FileTextIcon,
  FolderOpenIcon,
  LinkIcon,
  MonitorIcon,
} from "@phosphor-icons/react"

import { Button } from "@/components/ui/button"
import { api } from "@/lib/api"
import { closeGpuHelp, copyReport, recheckGpu, setGpu, useApp } from "@/lib/store"
import { cn } from "@/lib/utils"
import { Shell } from "./Shell"

/* Советы, когда нейросеть не запускается или не видит видеокарту (обещано на DTF: у человека с RTX 5070
   помогли свежий драйвер и отключённая встроенная графика). Порядок — от самого частого к редкому. */

interface TipItem {
  title: string
  body: ReactNode
  actions?: ReactNode
}

function TipRow({ n, item }: { n: number; item: TipItem }) {
  return (
    <li className="grid grid-cols-[28px_1fr] gap-x-2 border-t border-hairline py-3 first:border-t-0 first:pt-0">
      <span className="hud-num pt-0.5 text-[12px] text-signal">{String(n).padStart(2, "0")}</span>
      <div className="min-w-0">
        <div className="text-[13.5px] font-medium">{item.title}</div>
        <div className="mt-1 text-[12.5px] leading-[1.6] text-dim">{item.body}</div>
        {item.actions && <div className="mt-2 flex flex-wrap gap-2">{item.actions}</div>}
      </div>
    </li>
  )
}

function LinkButton({ url, children }: { url: string; children: ReactNode }) {
  return (
    <Button size="sm" variant="outline" onClick={() => api().open_url(url)}>
      <LinkIcon />
      {children}
    </Button>
  )
}

export function GpuHelpDialog() {
  const g = useApp((s) => s.gpuHelp)
  const info = g?.info
  const win = !info || info.platform === "win32"

  let seen = "проверяю…"
  if (info) {
    if (info.gpus?.length) seen = info.gpus.map((x) => `${x.name} (${Math.round(x.vram_gb)} ГБ)`).join(", ")
    else if (info.gpu_error) seen = `видеокарту опросить не удалось — ${info.gpu_error}`
    else if (!info.exe) seen = "движок нейросети ещё не скачан"
    else seen = "ни одной видеокарты"
  }
  const fellToCpu = info?.start_mode === "cpu" && info.use_gpu

  const tips: TipItem[] = []
  if (win) {
    tips.push({
      title: "Обновите драйвер видеокарты",
      body: (
        <>
          Самая частая причина. Скачайте свежий драйвер с сайта производителя (не через Центр обновлений Windows),
          установите и перезагрузите ПК. Нейросеть работает с видеокартой через Vulkan, а он приходит вместе с драйвером.
        </>
      ),
      actions: (
        <>
          <LinkButton url="https://www.nvidia.com/ru-ru/drivers/">NVIDIA</LinkButton>
          <LinkButton url="https://www.amd.com/ru/support/download/drivers.html">AMD</LinkButton>
          <LinkButton url="https://www.intel.com/content/www/us/en/download-center/home.html">Intel</LinkButton>
        </>
      ),
    })
    tips.push({
      title: "Две видеокарты: укажите Windows, какую отдавать нейросети",
      body: (
        <>
          Если в процессор встроена своя графика, нейросеть может попасть на неё и упасть. Откройте настройки графики →
          «Обзор» → выберите движок нейросети llama-server.exe (кнопка ниже покажет, где он) → «Параметры» → «Высокая
          производительность». На настольном ПК, где монитор подключён к отдельной видеокарте, можно отключить встроенную в
          Диспетчере устройств: «Видеоадаптеры» → Intel или AMD Graphics → «Отключить устройство» (включить обратно —
          там же). На ноутбуке встроенную не отключайте: может пропасть изображение.
        </>
      ),
      actions: (
        <>
          <Button size="sm" variant="outline" onClick={() => api().open_system("graphics")}>
            <MonitorIcon />
            Настройки графики
          </Button>
          {info?.exe && (
            <Button size="sm" variant="outline" onClick={() => api().reveal(info.exe)}>
              <FolderOpenIcon />
              Показать llama-server.exe
            </Button>
          )}
          <Button size="sm" variant="ghost" onClick={() => api().open_system("devices")}>
            <CpuIcon />
            Диспетчер устройств
          </Button>
        </>
      ),
    })
    tips.push({
      title: "Закройте оверлеи",
      body: (
        <>
          MSI Afterburner и RivaTuner, OBS, Discord, оверлеи NVIDIA и Steam встраиваются в каждую программу, которая
          работает с видеокартой, и могут ронять нейросеть на старте. Программа сама пробует запускать её без них, но
          иногда помогает только закрыть их совсем.
        </>
      ),
    })
  } else {
    tips.push({
      title: info?.steamdeck ? "Обновите SteamOS и перезагрузите Deck" : "Обновите систему и драйвер Mesa",
      body: (
        <>
          Нейросеть работает с видеокартой через Vulkan, а драйвер приходит с обновлениями системы.
          {info?.steamdeck ? " Настройки → Система → Обновления, затем перезагрузка." : ""}
        </>
      ),
    })
  }
  tips.push({
    title: "Не хватает видеопамяти: модель полегче или процессор",
    body: (
      <>
        Большой модели может не хватить памяти видеокарты, особенно когда рядом открыта игра. Выберите модель полегче или
        выключите видеокарту для нейросети: она будет работать на процессоре — медленнее, но надёжно.
      </>
    ),
    actions:
      info?.use_gpu !== false ? (
        <Button
          size="sm"
          variant="outline"
          onClick={() => {
            setGpu(false)
            closeGpuHelp()
          }}
        >
          <CpuIcon />
          Работать на процессоре
        </Button>
      ) : undefined,
  })
  if (win)
    tips.push({
      title: "Антивирус",
      body: (
        <>
          Антивирус мог заблокировать или удалить движок нейросети llama-server.exe (программа скачивает его с GitHub проекта
          llama.cpp). Добавьте папку данных программы в исключения и скачайте модель ещё раз.
        </>
      ),
    })
  tips.push({
    title: "Не помогло — напишите автору",
    body: <>Скопируйте отчёт об ошибке — в нём есть журнал запуска нейросети — и пришлите в Telegram или на GitHub.</>,
    actions: (
      <>
        <Button size="sm" variant="outline" onClick={copyReport}>
          <CopyIcon />
          Скопировать отчёт об ошибке
        </Button>
        {info?.log && (
          <Button size="sm" variant="ghost" onClick={() => api().open_file(info.log)}>
            <FileTextIcon />
            Журнал нейросети
          </Button>
        )}
      </>
    ),
  })

  return (
    <Shell
      open={!!g?.open}
      onClose={closeGpuHelp}
      kicker="советы · нейросеть и видеокарта"
      title="Нейросеть не запускается или не видит видеокарту"
      description={
        <>
          Нейросеть видит: <span className="text-foreground">{seen}</span>
          {fellToCpu ? ". С видеокартой она упала и сейчас работает на процессоре." : ""}
        </>
      }
      width={680}
      footer={
        <>
          {g?.checked && <span className="mr-auto self-center text-[12.5px] text-dim">{g.checked}</span>}
          <Button variant="outline" disabled={g?.checking} onClick={recheckGpu}>
            <ArrowsClockwiseIcon className={cn(g?.checking && "animate-spin")} />
            Проверить снова
          </Button>
          <Button onClick={closeGpuHelp}>Готово</Button>
        </>
      }
    >
      <ol className="flex flex-col">
        {tips.map((t, i) => (
          <TipRow key={t.title} n={i + 1} item={t} />
        ))}
      </ol>
    </Shell>
  )
}
