# DSH-native OpenAI proxy — Implementation Plan

> **For agentic workers:** Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Довести DSH-native режим Relay до архитектуры с session map, дельтой, нативными tool_calls, SSE (reasoning/text/tool_calls/usage), компактификацией истории, снижением reasoning на рутинных шагах и восстановлением без двойного расхода.

**Architecture:** Изменения локальны: `engine.mjs` (политики контекста/reasoning, промпт нативных форматов, fallback и сохранение сессии), `bridge.py` (usage и фрагментация `tool_calls` в SSE), тесты и документация. Протокол worker↔bridge не меняется.

**Tech Stack:** Node.js ESM (`node:assert`), Python 3.13 (`unittest`-подобные скрипты без фреймворка), OpenAI Chat Completions SSE.

**Spec:** `docs/superpowers/specs/2026-12-30-dsh-native-full.spec.md`

## Global Constraints

- Node ≥ 20 (`node --experimental-...` не требуется), Python 3.11+.
- Не менять формат ответа `/v1/chat/completions` для не-DSH клиентов: при
  `stream_options.include_usage` — как раньше; tool_calls одним чанком для
  не-DSH.
- `MT_SESSION_TTL_MS` (по умолчанию 7 дней), `MT_TOOL_RESULT_CHARS` (8000),
  `MT_HISTORY_CHARS` (240000), `MT_HISTORY_KEEP` (16),
  `MT_ROUTINE_REASONING` (1), `MT_PROMPT_MAX_RETRIES` (1),
  `MT_PROMPT_RETRY_DELAY_MS` (1000).
- Существующие тесты `test_deepseek_recovery.mjs`, `test_engine.mjs`,
  `test_moa_*.mjs`, `test_bridge.py` (кроме явно обновляемых ожиданий)
  должны остаться зелёными.

## Review Focus

1. `prefix_mismatch` после DSH-компактификации: сессия пересоздаётся с
   компактифицированной историей и не зависает.
2. Ошибка gateway (повторный `dispatch_accepted`): состояние нативной сессии
   сохраняется, следующий шаг всё ещё delta, `creates===1`.
3. Смена варианта (max→high на рутинном шаге) не должна сбрасывать кэш сессии.
4. `tool_calls` фрагментами для DSH: склейка всех `arguments` даёт валидный JSON.
5. Урезание tool-результата не ломает хеши исходной истории (`state.hashes`).
6. `fallback` на full происходит только при ошибке формата/пустого вывода,
   а не при любой ошибке delta-пути.

---

### Task 1: Политики контекста и reasoning в `engine.mjs`

**Files:**
- Modify: `engine.mjs`
- Test: `test_dsh_native.mjs`

**Interfaces:**
- Produces: `trimToolResults(msgs, maxChars)`, `compactHistory(msgs, {maxChars, keepMessages})`,
  `routineVariant(variant, msgs)`, `historyPolicy()`.
- `sessionModelKey` больше не включает `variant`.
- `fallbackAllowed(error)` — только `UPSTREAM_TOOL_FORMAT` / `UPSTREAM_EMPTY_OUTPUT`.
- `run` сохраняет state сессии при не-форматной ошибке delta-шага.
- `promptSession` использует env-лимиты повторов.
- `runFull`/`runIncremental` используют `trimToolResults`/`compactHistory` и
  `routineVariant`; `runFull` использует нативную инструкцию для DSML/GCML.

- [ ] **Step 1: Написать падающие тесты в `test_dsh_native.mjs`**

  Кейсы:
  - нативный DSML-ответ модели → `result.call.name==="bash"`, повторов нет;
  - `sessionModelKey`: routine-шаг (последнее сообщение `role:"tool"`,
    `variant:"max"`) → в `prompt.body.variant === "high"`, `creates===1`;
  - tool-результат 20000 символов → в промпте следующей дельты меньше
    20000 и есть `[truncated`;
  - `compactHistory`/unit: история > `MT_HISTORY_CHARS` → длина входа
    ограничена, есть маркер `[Relay compacted`, первая оставленная
    запись — user;
  - gateway на delta-шаге (2 `dispatch_accepted` подряд) → ошибка
    `UPSTREAM_GATEWAY`, `prompt` вызван 2 раза, затем следующий успешный
    шаг по-прежнему delta (`creates===1`);
  - не-форматная ошибка delta-шага (`session_prompt_failed` с 500) → ошибка
    без `runFull`, `creates===1`, следующий успешный шаг — delta.

- [ ] **Step 2: Запустить `node test_dsh_native.mjs` — убедиться в FAIL**

- [ ] **Step 3: Реализовать в `engine.mjs`**

  - `envInt(name, fallback, min, max)`;
  - `trimToolResults`, `compactHistory`, `routineVariant`, `historyPolicy`;
  - `sessionModelKey(model, tools)` без variant;
  - `fallbackAllowed`; сохранение state при не-форматной ошибке;
  - `promptSession` с env-лимитами;
  - `nativeToolPrompt(dialect)` — текст инструкции DSML/GCML/JSON;
  - применить политики в `runIncremental`/`runFull`.

- [ ] **Step 4: Запустить `node test_dsh_native.mjs` и `node test_deepseek_recovery.mjs` — PASS**

- [ ] **Step 5: Commit** (не коммитить без явной просьбы пользователя — пропустить)

### Task 2: SSE `usage` и фрагментация `tool_calls` в `bridge.py`

**Files:**
- Modify: `bridge.py`
- Test: `test_bridge.py`

**Interfaces:**
- DSH-native stream: usage-чанк отправляется и без `stream_options.include_usage`.
- DSH-native stream tool_calls: первый чанк — `[{index,id,type,function:{name,arguments:""}}]`,
  далее чанки `[{index,function:{arguments: fragment}}]` с шагом 1024 символа.
- Не-DSH: поведение без изменений.

- [ ] **Step 1: Добавить тесты в `test_bridge.py`**
  - DSH-native, `stream:true`, без `include_usage` → в конце приходит
    `usage` (`total_tokens` совпадает);
  - DSH-native tool streaming: собрать все `tool_calls` чанки по `index`,
    склеить `arguments` → `json.loads(...)['value']` совпадает, имя/id есть,
    `finish_reason=='tool_calls'`.

- [ ] **Step 2: Запустить `python test_bridge.py` — FAIL**

- [ ] **Step 3: Реализовать в `bridge.py`**

  - условие usage: `include_usage or job.payload.get('dshNative')`;
  - функция `send_tool_calls(delta)` с ветвлением по `dshNative`.

- [ ] **Step 4: `python test_bridge.py` — PASS**

### Task 3: Документация

**Files:**
- Modify: `docs/dsh.md`

- [ ] **Step 1: Обновить раздел «Ограничения»** — убрать неверные пункты
  про reasoning и стриминг tool calls, описать `usage`, env-переменные,
  компактификацию, routine reasoning.
- [ ] **Step 2: Проверить, что описание соответствует коду (grep по env-именам).**

### Task 4: Полная проверка и отказоустойчивость

**Files:**
- Test: `test_bridge.py`, `test_dsh_native.mjs`, `test_deepseek_recovery.mjs`,
  `test_moa_recovery.mjs`, `test_moa_catalog.mjs`, `test_engine.mjs`,
  `test_hardening.py`, `test_job_lifecycle.py`, `test_sse_wait.py`,
  `test_monitor_history.py`, `test_relay_sessions.py`, `test_install.py`

- [ ] **Step 1: Прогнать перечисленные тесты; зафиксировать вывод.**
- [ ] **Step 2: При наличии `dsh` — `python test_dsh_integration.py`
  (иначе зафиксировать SKIP).**
- [ ] **Step 3: Проверить отказоустойчивость:**
  - повторный `dispatch_accepted` → `UPSTREAM_GATEWAY` (тест Task 1);
  - 500 от native-пути → без full-повтора (тест Task 1);
  - невалидный JSON-аргумент tool → guided retry (существующий тест);
  - большой контекст → компактификация (тест Task 1);
  - usage/tool chunks (тест Task 2).
