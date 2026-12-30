# DSH-native OpenAI proxy: доведение до полной реализации

Дата: 2026-12-30
Проект: `multitool-relay` (DSH-native режим)

## Цель

Привести Relay к архитектуре, заявленной для длинных DSH-сессий:

- DSH → Relay `/v1/chat/completions` (`stream=true`, `tools=[...]`);
- session map: DSH-сессия → нативная OpenCode-сессия;
- передача только дельты сообщений;
- нативные tool calls (DSML/GCML), JSON `{"call":...}` — только fallback при ошибке формата;
- SSE: `reasoning_content`, текст, `tool_calls` (фрагментами), `usage` в конце;
- ограничение контекста: срез/компактификация истории и урезание tool-результатов;
- снижение reasoning на рутинных шагах (после tool-результата);
- восстановление без двойного расхода: один повтор текущего шага при
  `dispatch_accepted`, сохранение состояния сессии при сбое, `UPSTREAM_GATEWAY`
  при невосстановимом шлюзе.

## Исходное состояние (baseline)

Уже реализовано: `sessionCache` по `dshSession` (`engine.mjs:496-558`),
дельта-передача (`inspectSessionDelta` / `runIncremental`), `reasoning_content`
в SSE для DSH-native (`bridge.py:1008-1013`), разбор DSML/GCML и JSON
(`decodeToolReply`), один повтор при `dispatch_accepted`
(`promptSession`, `engine.mjs:64-77`), `friendlyError` → `UPSTREAM_GATEWAY`.

Пробелы (по результатам аудита):

1. `fallbackAllowed` пропускает в полный `runFull` почти любую ошибку дельты,
   кроме gateway/limit/overflow/отмены — не только ошибку формата; это двойной
   расход длинного контекста.
2. При ошибке delta-шага `sessionCache.delete(key)` удаляет состояние сессии,
   даже когда его нужно сохранить.
3. `sessionModelKey` включает `variant`, поэтому смена reasoning-уровня
   сбрасывает нативную сессию.
4. Нет компактификации/среза истории и ограничения размера tool-результатов.
5. Нет снижения reasoning на рутинных шагах.
6. Промпт просит JSON `{"call":...}` даже для моделей с нативными форматами
   DSML/GCML; нативный формат должен быть основным, JSON — fallback.
7. `usage` отдаётся только при `stream_options.include_usage=true`; DSH-native
   его не получает.
8. `tool_calls` в SSE приходят одним чанком целиком; нет фрагментации arguments.
9. Документация (`docs/dsh.md`) устарела: утверждает, что reasoning не
   возвращается и tool calls не стримятся.

## Решения и требования

### R1. Session map
- Ключ сессии — `job.dshSession` из `bridge.py` (`X-DSH-Session-ID` либо
  хеш `client + system + первый user[:4000]`).
- `sessionModelKey` = `[providerID, modelID, [имена tools]]`; `variant` в ключ
  **не входит**. Смена reasoning-уровня не сбрасывает нативную сессию.
- При `prefix_mismatch` / `history_shorter` (DSH переписал историю) создаётся
  новая нативная сессия через `runFull` с компактифицированной историей.

### R2. Дельта
- `inspectSessionDelta` работает по сырым сообщениям DSH; `state.hashes`
  хранит хеши сырых сообщений (`rememberTranscript`), чтобы сжатие не ломало
  reuse.
- В `runIncremental` в промпт уходит `trimToolResults(delta)`; сама история
  в промпт не пересобирается.

### R3. Нативные tool calls, JSON — fallback
- Для `deepseek` (диалект `DSML`) и `gigachat-4-moa` (`GCML`) инструкция
  инструментов требует нативный формат первым:
  `<｜DSML｜tool_calls><｜DSML｜invoke name="NAME"><｜DSML｜parameter name="P" string="true">VALUE</｜DSML｜parameter></｜DSML｜invoke></｜DSML｜tool_calls>`
  (для GCML — `<｜GCML｜...>`).
- JSON `{"call":{"name":...,"arguments":{...}}}` разрешён как fallback.
- `decodeToolReply` сохраняет приоритет: `FINAL_ANSWER:` → native → JSON.
- При ошибке формата (`upstream_incomplete_tool_request`,
  `native_invalid_tool_call`, `native_invalid_argument`) выполняется один
  guided retry в той же нативной сессии с инструкцией вернуть JSON
  (`runFull`, существующее поведение).

### R4. SSE
- `reasoning_content` — потоково для DSH-native (существующее).
- `content` — потоково при `tools.length===0` (существующее). При наличии
  tools текст отдаётся финальным чанком: сохранение атомарности проверки
  аргументов и retry-контракта (`docs/dsh.md`), это осознанное ограничение.
- `tool_calls` для DSH-native (`job.dshNative`): первый чанк содержит
  `index`, `id`, `type`, `function.name`, `function.arguments: ""` для всех
  вызовов; затем аргументы каждого вызова фрагментами по 1024 символа
  (`function.arguments`). Для не-DSH клиентов — прежний одиночный чанк.
- `usage` в конце: отдаётся при `stream_options.include_usage===true` **или**
  при `X-DSH-Native/1`. Формат — `{choices: [], usage}`.

### R5. Ограничение контекста
- `trimToolResults(msgs, maxChars)`: у `role==='tool'` с `content` длиннее
  `MT_TOOL_RESULT_CHARS` (по умолчанию 8000) остаётся префикс и маркер
  `\n...[truncated N chars]`. Не мутирует исходный массив.
- `compactHistory(msgs, {maxChars, keepMessages})`:
  - если `JSON.stringify(msgs).length <= maxChars` — массив без изменений;
  - иначе оставить хвост из последних `keepMessages` сообщений
    (`MT_HISTORY_KEEP`, по умолчанию 16), сдвинуть границу до ближайшего
    user-сообщения (не разрывать пару tool_call→tool), перед ним вставить
    `{role:'user', content:'[Relay compacted older history: N messages omitted …]'}`.
  - `maxChars` = `MT_HISTORY_CHARS` (по умолчанию 240000).
- Применение: `runFull` — к `msgs` перед сборкой input; `runIncremental` —
  только `trimToolResults(delta)` (не компактифицировать дельту). Хеши в
  state — по сырым сообщениям.

### R6. Reasoning
- `routineVariant(variant, msgs)`:
  - включено, если `MT_ROUTINE_REASONING` не `0`;
  - шаг рутинный, если последнее сообщение `msgs` имеет `role==='tool'`
    (продолжение после результата инструмента);
  - `max → high`, `high → medium`, остальные без изменений; ниже medium не
    опускаем.
- Применяется к `variant` в `runIncremental` и `runFull` (значение `prompt.body.variant`),
  проверка `data.info.variant` — по эффективному варианту.
- `sessionModelKey` не зависит от variant (R1), так что снижение не рвёт кэш.

### R7. Восстановление
- `promptSession`: не более `MT_PROMPT_MAX_RETRIES` (по умолчанию 1) повторов
  текущего шага при gateway-сбое (`dispatch_accepted`, `dispatch_recovery`,
  «Восстановить ответ не удалось»), пауза `MT_PROMPT_RETRY_DELAY_MS`
  (по умолчанию 1000 мс). После исчерпания — `session_prompt_failed`,
  `friendlyError` → `UPSTREAM_GATEWAY`.
- `fallbackAllowed(error)` истинно только для ошибок формата/пустого вывода:
  `friendlyError` ∈ {`UPSTREAM_TOOL_FORMAT`, `UPSTREAM_EMPTY_OUTPUT`},
  и не `bridge_job_cancelled`. Остальные ошибки не запускают `runFull`.
- В `run` при ошибке delta-пути:
  - если `fallbackAllowed` — удалить state сессии (будет создана новая в `runFull`);
  - иначе — state **сохранить** (`touchSession`), пробросить ошибку клиенту.
- Счётчики диагностики: `delta_failed`/`fallback`/`fallback_failed` и
  `fullReasons`/`fallbackReasons` продолжают отражать пути.

### R8. Документация и тесты
- Обновить `docs/dsh.md` (SSE, usage, env, ограничения).
- `test_dsh_native.mjs`: нативный DSML-вызов без retry; routine variant;
  trim tool-результатов; компактификация; сохранение сессии при gateway
  (после ошибки следующий шаг снова delta, `creates===1`); ограничение
  повторов; отсутствие full-fallback на не-форматную ошибку.
- `test_bridge.py`: DSH-native usage без `include_usage`; фрагментация
  `tool_calls` (сборка аргументов из чанков).
- Не менять существующие контракты, которые покрыты тестами
  (`test_deepseek_recovery.mjs`, `test_engine.mjs`, `test_moa_*`).

## Вне объёма
- Потоковый `content` при наличии `tools` (сохраняется финальный чанк —
  требование атомарной проверки tool-аргументов и retry).
- Изменение протокола worker↔bridge (новые типы `/delta`).
- Реальный сетевой e2e с установленным DSH (проверяется по существующим
  `test_dsh_integration.py` при наличии `dsh`).
