# Интерфейс окна программы

React + Tailwind + [shadcn/ui](https://ui.shadcn.com) (стиль `radix-lyra`), значки Phosphor,
шрифты Geist и JetBrains Mono (с кириллицей, кладутся в сборку — интернет окну не нужен).

```bash
npm install
npm run dev      # http://localhost:5199 — без Python, на тестовых данных (src/dev/mock.ts)
npm run build    # → ../russificator/ui/web, её открывает окно pywebview
npm run lint
```

Что где:

- `src/lib/store.ts` — состояние и все действия: вызовы Python (`window.pywebview.api`, методы
  класса `Api` в `russificator/ui/app.py`) и события от него (`window.onBackendEvent`).
- `src/components/neural/field.ts` — нити перевода на холсте: фон окна (`ambient`) и узел
  перевода (`junction`), тянутся к курсору, по ним бегут импульсы, пока идёт работа.
- `src/pages/*` — страницы, `src/dialogs/Dialogs.tsx` — окна, `src/components/ui/*` — компоненты
  shadcn/ui (`npx shadcn@latest add …`).

Сигнальный цвет меняется со способом перевода (`data-mode` на `<html>`): машинный — бирюзовый,
нейросеть на ПК — янтарный, облако — маджента, живой перевод — зелёный.

Собранная страница лежит в репозитории. Если исходники поменяли, а собрать забыли,
`tests/test_ui_api.py` упадёт.
