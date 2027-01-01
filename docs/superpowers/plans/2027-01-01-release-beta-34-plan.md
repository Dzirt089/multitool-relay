# Release beta.34 — Implementation Plan

> **For agentic workers:** Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Закоммитить и опубликовать исправление Relay как `v0.1.0-beta.34` и обновить локальную установку.

**Architecture:** Бамп трёх версий (`Setup.cs` FileVersion и InformationalVersion, `WidgetVersion`, `CHANGELOG.md`), коммит + push в `main`, публикация через `installer/publish-update.ps1` с подписанным `relay-update.json`, затем скачивание EXE из GitHub Release и обновление локального Relay.

**Tech Stack:** Git, GitHub CLI (`gh`), PowerShell, Python, встроенный C# компилятор Windows.

**Spec:** `docs/superpowers/specs/2027-01-01-release-beta-34.spec.md`

## Global Constraints

- Не коммитить `.vs/` и временные файлы.
- Не подменять существующий ключ подписи `installer/update-public-key.xml`.
- Не перезаписывать уже опубликованный тег/релиз.
- Коммит и push — только в `origin/main` по явной просьбе пользователя.

## Review Focus

1. `Setup.cs` FileVersion `0.1.0.34` согласован с `0.1.0-beta.34` для
   `CanUpdateVersion` в `widget.ps1`.
2. `WidgetVersion` и `AssemblyInformationalVersion` совпадают — иначе
   `installer/package.py` остановит сборку.
3. Публикация не выполняется без подписанного манифеста; при отсутствии
   защищённого ключа фиксируется блокер и не создаётся фиктивный релиз.

---

### Task 1: Бамп версии и запись изменений

**Files:**
- Modify: `installer/Setup.cs`
- Modify: `widget.ps1`
- Modify: `CHANGELOG.md`

- [ ] **Step 1: Изменить версии на `0.1.0-beta.34` / FileVersion `0.1.0.34`**
- [ ] **Step 2: Добавить запись `## 0.1.0-beta.34` в `CHANGELOG.md`**
- [ ] **Step 3: Прогнать `python -B installer/test-update.py`, `python -B test_widget.py` и Node-тесты**

### Task 2: Коммит и отправка в git

**Files:**
- Все изменения исправления и бампа версии, кроме `.vs/`.

- [ ] **Step 1: Проверить `git status` и дифф**
- [ ] **Step 2: `git add` нужных файлов и коммит**
- [ ] **Step 3: `git push origin main`**

### Task 3: Сборка, публикация и обновление

- [ ] **Step 1: Собрать `MultiTool-Relay-Setup.exe` и проверить версию EXE**
- [ ] **Step 2: Опубликовать `v0.1.0-beta.34` с подписанным манифестом через `installer/publish-update.ps1`**
- [ ] **Step 3: Скачать установщик из релиза и обновить локальный Relay**
- [ ] **Step 4: Проверить версию/статус Relay после обновления**
