import { useState } from "react"
import { ArrowsClockwiseIcon, PlusIcon, XIcon } from "@phosphor-icons/react"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Switch } from "@/components/ui/switch"
import { PageHeader, Panel, Wrap, PathText, SettingRow } from "@/components/hud"
import { setSplashEnabled, splashEnabled } from "@/components/scene/Splash"
import {
  addLibFolder,
  addToSteam,
  checkUpdate,
  pickDataDir,
  pickSettingFile,
  removeLibFolder,
  resetDataDir,
  saveSetting,
  useApp,
} from "@/lib/store"

export function SettingsPage() {
  const init = useApp((s) => s.init)!
  const st = init.settings
  const folders = useApp((s) => s.libFolders)
  const updInfo = useApp((s) => s.updInfo)
  const [splash, setSplash] = useState(splashEnabled)

  return (
    <Wrap className="pb-6">
      <PageHeader kicker="файлы, скорость, окно, обновления" title="Настройки">
        Всё уже настроено по умолчанию — менять ничего не обязательно.
      </PageHeader>

      <Panel index="01" title="Файлы и папки" state="done" flush>
        <SettingRow
          title="Папка данных"
          desc="Модели (до 7 ГБ), кэш переводов и проекты. Удобно вынести на диск, где больше места."
          extra={<PathText className="mt-1.5">{init.data_dir}</PathText>}
        >
          <Button variant="ghost" onClick={resetDataDir}>
            По умолчанию
          </Button>
          <Button variant="outline" onClick={pickDataDir}>
            Изменить…
          </Button>
        </SettingRow>
        <SettingRow
          title="Шрифт с кириллицей"
          desc="Подключается к игре, если в её шрифте нет русских букв. По умолчанию — встроенный PT Sans."
          extra={<PathText className="mt-1.5">{st.font_path || "Встроенный PT Sans"}</PathText>}
        >
          <Button variant="ghost" onClick={() => saveSetting({ font_path: "" })}>
            Встроенный
          </Button>
          <Button variant="outline" onClick={() => pickSettingFile("font")}>
            Выбрать .ttf…
          </Button>
        </SettingRow>
        <SettingRow
          title="Папки для поиска игр"
          desc="«Мои игры» находят Steam, GOG, Epic, Ubisoft, itch.io и Game Pass сами. Здесь — папки, где игры лежат просто так (например, D:\Games)."
          extra={
            <div className="mt-2 flex flex-col">
              {folders.length ? (
                folders.map((f) => (
                  <div key={f} className="flex max-w-[560px] items-center gap-2 border-b border-hairline py-1 last:border-b-0">
                    <PathText className="flex-1">{f}</PathText>
                    <Button variant="ghost" size="icon-xs" aria-label="Убрать" onClick={() => removeLibFolder(f)}>
                      <XIcon />
                    </Button>
                  </div>
                ))
              ) : (
                <span className="text-[12.5px] text-faint">Не добавлены</span>
              )}
            </div>
          }
        >
          <Button variant="outline" onClick={addLibFolder}>
            <PlusIcon />
            Добавить…
          </Button>
        </SettingRow>
        <SettingRow
          title="Своя модель GGUF"
          desc="Для опытных: любая модель llama.cpp вместо Gemma 4 в режиме «Нейросеть на ПК»."
          extra={<PathText className="mt-1.5">{st.local_custom_model || "Не используется — Gemma 4 из списка моделей"}</PathText>}
        >
          <Button variant="ghost" onClick={() => saveSetting({ local_custom_model: "" })}>
            Не использовать
          </Button>
          <Button variant="outline" onClick={() => pickSettingFile("gguf")}>
            Выбрать…
          </Button>
        </SettingRow>
      </Panel>

      <Panel index="02" title="Скорость" state="done" flush className="mt-4">
        <SettingRow title="Потоки процессора" desc="Для машинного перевода и нейросети на ПК. 0 — автоматически.">
          <NumberField key={st.threads || 0} value={st.threads || 0} min={0} max={64} onCommit={(v) => saveSetting({ threads: Math.max(0, v || 0) })} />
        </SettingRow>
        <SettingRow
          title="Одновременных запросов к облаку"
          desc="Больше — быстрее, но бесплатные тарифы могут ограничивать частоту запросов."
        >
          <NumberField
            key={st.cloud_parallel || 4}
            value={st.cloud_parallel || 4}
            min={1}
            max={16}
            onCommit={(v) => saveSetting({ cloud_parallel: Math.min(16, Math.max(1, v || 4)) })}
          />
        </SettingRow>
      </Panel>

      {init.platform === "linux" && init.frozen && !init.in_steam && (
        <Panel title="Steam Deck" state="done" flush className="mt-4">
          <SettingRow
            title="В библиотеке Steam"
            desc="«Русификатор игр» среди сторонних игр Steam — чтобы запускать его и из игрового режима. Установщик предлагает это сам; если вы отказались — добавьте здесь."
          >
            <Button variant="outline" onClick={addToSteam}>
              Добавить в Steam
            </Button>
          </SettingRow>
        </Panel>
      )}

      <Panel index="03" title="Окно" state="done" flush className="mt-4">
        <SettingRow
          title="Заставка при запуске"
          desc="Ночной кадр из точек проявляется слева направо — пара секунд, щелчок или любая клавиша её пропускают."
        >
          <Switch
            checked={splash}
            onCheckedChange={(v) => {
              setSplashEnabled(v)
              setSplash(v)
            }}
          />
        </SettingRow>
      </Panel>

      <Panel index="04" title="Обновления" state="done" flush className="mt-4">
        <SettingRow title="Проверять обновления" desc={updInfo}>
          <Button variant="ghost" size="sm" onClick={() => checkUpdate(true)}>
            <ArrowsClockwiseIcon />
            Проверить сейчас
          </Button>
          <Switch checked={st.check_updates !== false} onCheckedChange={(v) => saveSetting({ check_updates: v })} />
        </SettingRow>
      </Panel>

      <Panel index="05" title="О программе" className="mt-4">
        <div className="text-[15px] font-medium">
          Русификатор игр <span className="hud-num text-faint">v{init.version}</span>
        </div>
        <p className="mt-2 max-w-[80ch] text-[12.5px] leading-[1.6] text-faint">
          Свободная программа с открытым кодом под лицензией GNU GPL v3. Всё работает на вашем компьютере, без серверов и
          аккаунтов. Машинный перевод — Hy-MT2 (Tencent, Apache 2.0) и OPUS-MT (Helsinki-NLP, CC-BY 4.0), нейросеть — Gemma 4 (Apache 2.0) на llama.cpp
          (MIT), шрифт — PT Sans (SIL OFL 1.1). Интерфейс — shadcn/ui (MIT), значки — Phosphor (MIT), шрифты интерфейса — Geist и
          JetBrains Mono (SIL OFL 1.1).
        </p>
      </Panel>
    </Wrap>
  )
}

function NumberField({
  value,
  min,
  max,
  onCommit,
}: {
  value: number
  min: number
  max: number
  onCommit: (v: number) => void
}) {
  const [text, setText] = useState(String(value))
  const commit = () => onCommit(+text)
  return (
    <Input
      type="number"
      min={min}
      max={max}
      value={text}
      onChange={(e) => setText(e.target.value)}
      onBlur={commit}
      onKeyDown={(e) => e.key === "Enter" && commit()}
      className="hud-num h-9 w-20 text-center text-[13px]"
    />
  )
}
