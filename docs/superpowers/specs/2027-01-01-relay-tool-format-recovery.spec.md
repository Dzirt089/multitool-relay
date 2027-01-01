# Восстановление после неканонического DSML и нескольких JSON-вызовов

Дата: 2027-01-01
Проект: `multitool-relay`

## Симптом

В чате Multitool Desktop ход завершился ошибкой
`MultiTool returned an invalid tool request. No tool was run.` (`PI_AI_ERROR`),
HTTP 422 / `upstream_tool_format` моста Relay.

Журнал `relay-monitor-history.dpapi` зафиксировал один запрос с DSH-native
дельтой (`messageCount: 15`, `deltaCandidates: 1`), который прошёл цепочку:

1. Delta-ответ DeepSeek V4.1 Flash: точный `<｜DSML｜calls>` с двумя
   `read`-вызовами. При выключенных параллельных вызовах декодер выбросил
   `native_invalid_tool_call`, и `fallbackAllowed` запустил полный повтор.
2. Полный ответ: проза + `<｜DSML｜ calls>` (пробел после токена) с двумя
   `pwsh`-вызовами. `decodeInlineNativeCall` не нашёл открывающий тег с
   пробелом и вернул `null`; `embeddedToolEnvelope` дал
   `upstream_incomplete_tool_request`, запустив guided retry.
3. Retry-ответ: шесть самостоятельных JSON-объектов
   `{"call":{"name":...}}`, разделённых пустыми строками. `decodeToolReply`
   с `requireEnvelope=true` попытался разобрать весь текст как один JSON,
   получил `upstream_incomplete_tool_request`; `friendlyError` превратил его
   в `UPSTREAM_TOOL_FORMAT` → 422.

## Требования

### R1. `decodeInlineNativeCall`

- При выключенных параллельных вызовах из exact-alternate конверта
  `<｜DSML｜calls>` восстанавливается первый разрешённый вызов — так же, как уже
  делается для канонического `<｜DSML｜tool_calls>`. При `parallel=true` группа
  из нескольких вызовов по-прежнему возвращается как `{calls:[...]}`.
- Неизвестный инструмент, неполный вызов, проза вокруг конверта и
  double-bar `<｜｜DSML｜｜ calls>` не восстанавливаются (контракт существующих
  тестов сохраняется).

### R2. Поведение guided retry

- Несколько самостоятельных JSON-вызовов в retry по-прежнему являются ошибкой
  формата (`upstream_incomplete_tool_request`): контракт закреплён тестом
  `two calls on retry`. Исправление должно не допускать этого пути, корректно
  разбирая неканонический DSML на первом проходе.
- Схема аргументов и список разрешённых инструментов не ослабляются.

### R3. Промпт нативных вызовов

- При `parallel=false` инструкция явно требует один вызов инструмента за ответ,
  чтобы модель не группировала несколько `invoke`/JSON-вызовов.

## Вне объёма

- Изменение контракта `parallel_tool_calls`: группы по-прежнему только opt-in.
- Ослабление проверки схемы аргументов и списка разрешённых инструментов.
