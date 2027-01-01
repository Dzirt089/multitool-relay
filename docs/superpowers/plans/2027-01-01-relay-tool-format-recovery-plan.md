# Relay Tool Format Recovery — Implementation Plan

> **For agentic workers:** Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Устранить 422 `UPSTREAM_TOOL_FORMAT` на неканонических ответах DeepSeek V4.1 Flash (DSML `calls` с пробелом/несколькими invoke и несколько JSON-вызовов в retry).

**Architecture:** Исправления локальны в `engine.mjs`: восстановление первого вызова для non-parallel exact-alternate конверта в `decodeInlineNativeCall` и явная инструкция «один вызов» при `parallel=false`. Регрессионные тесты — в `test_deepseek_recovery.mjs` и `test_dsh_native.mjs`. Разбор серии JSON-объектов не добавляется: контракт `two calls on retry` требует ошибку.

**Tech Stack:** Node.js ESM (`node:assert/strict`), Python (`test_bridge.py` не меняется).

**Spec:** `docs/superpowers/specs/2027-01-01-relay-tool-format-recovery.spec.md`

## Global Constraints

- Не менять контракт opt-in `parallel_tool_calls`; существующие тесты
  `test_engine.mjs`, `test_deepseek_recovery.mjs`, `test_moa_recovery.mjs`,
  `test_dsh_native.mjs`, `test_bridge.py` остаются зелёными.
- Не пропускать вызов без проверки допустимого имени инструмента и схемы.
- Коммиты не создавать без явной просьбы пользователя.

## Review Focus

1. Exact `<｜DSML｜calls>` с двумя `invoke` при `parallel=false` — берётся первый
   вызов, при `parallel=true` — вся группа `{calls}`.
2. Проза/чужой диалект вокруг конверта по-прежнему уходят в retry, а не
   исполняются молча.
3. Существующий контракт `two calls on retry` и остальные негативные кейсы
   декодера остаются без изменений.
4. Неизвестный инструмент / массив аргументов / неполный JSON по-прежнему
   дают ошибку формата.

---

### Task 1: Регрессионные тесты декодера

**Files:**
- Modify: `test_deepseek_recovery.mjs`
- Modify: `test_dsh_native.mjs`

**Interfaces:**
- `decodeInlineNativeCall` — внутренняя функция `engine.mjs`.
- `run(ctx, dir, job, matches, ...)` — публичная точка входа.

- [ ] **Step 1: Добавить падающие тесты**

  В `test_deepseek_recovery.mjs`:
  - точный `<｜DSML｜calls>` с двумя `read`-вызовами при `parallel=false` →
    `{call}` первого read; при `parallel=true` → `{calls:[...]}`;

  В `test_dsh_native.mjs`:
  - delta-шаг кэшированной сессии, модель возвращает точный `<｜DSML｜calls>` с
    двумя `read`-вызовами при `parallel=false` → успешный первый вызов, новый
    сеанс OpenCode не создаётся (`creates===1`), `fallback` не растёт.

- [ ] **Step 2: Запустить `node test_deepseek_recovery.mjs` и `node test_dsh_native.mjs` — убедиться в FAIL**

- [ ] **Step 3: Реализовать исправления в `engine.mjs`**

  - `decodeInlineNativeCall`: не считать exact-alternate конверт с несколькими
    invoke поводом для `native_invalid_tool_call` при `parallel=false`
    (восстанавливать первый вызов), при `parallel=true` сохранить `{calls}`.
  - `toolCallInstruction`: при `allowParallel=false` добавить требование
    одного вызова за ответ.

- [ ] **Step 4: Запустить тесты — PASS**

  `node test_deepseek_recovery.mjs`
  `node test_dsh_native.mjs`
  `node test_engine.mjs`
  `node test_reliability.mjs`
  `node test_moa_recovery.mjs`
  `python test_bridge.py`

- [ ] **Step 5: Финальная верификация**

  Повторить все команды выше, вставить вывод в отчёт. Коммит не создавать.
