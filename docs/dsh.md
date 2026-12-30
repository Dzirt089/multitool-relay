# MultiTool Relay · DeepSeek Harness (DSH)

DSH подключается к Relay как обычный OpenAI-совместимый провайдер
`multitool-relay`. Отдельный ключ API не нужен: используется локальный ключ
моста и ваш вход в MultiTool Desktop.

## Установка через EXE (рекомендуется)

1. Скачайте `MultiTool-Relay-Setup.exe` и файл `.sha256` из
   [Releases](https://github.com/Dzirt089/multitool-relay/releases/latest).
2. Установите [DeepSeek Harness](https://www.deepseek.com/en/harness), один раз
   запустите его и закройте. При первом запуске создаётся профиль `desktop`.
3. Полностью закройте MultiTool, OpenCode, T3 Code и DeepSeek Harness,
   включая значки в трее.
4. Запустите `MultiTool-Relay-Setup.exe`, отметьте **DeepSeek Harness** и
   нажмите **«Установить»** (или **«Обновить»**). OpenCode и T3 Code не
   требуются.
5. Дождитесь сообщения об успешной установке, полностью перезапустите
   MultiTool Desktop и откройте DeepSeek Harness.
6. В настройках модели DeepSeek Harness выберите провайдера
   **MultiTool Relay** и модель **MultiTool DeepSeek V4.1 Flash**.
7. Отправьте: «Ответь только числом: 17 + 25. Не используй инструменты».
   Ответ `42` подтвердит подключение. Это настоящий запрос и он расходует
   лимит MultiTool.

Проверка без расхода лимита после установки:

```powershell
cd D:\Harness\Прочее\multitool-relay
.\install.cmd -DSH -Doctor
```

## Требования

- MultiTool Desktop установлен и выполнен вход в аккаунт.
- DeepSeek Harness установлен (проверено на 0.4.0-rc.1) и хотя бы раз запущен,
  чтобы существовал профиль `desktop` (или другой выбранный профиль).
- Для установки из исходников — 64-битный Python 3.11–3.14 с pip.

OpenCode и T3 Code для этого режима **не нужны**.

## Установка из исходников

Если EXE-установщик не используется, закройте DeepSeek Harness и выполните в
корне репозитория Relay:

```powershell
.\install.cmd -Target DSH
```

Другое имя профиля DSH:

```powershell
.\install.cmd -Target DSH -DshProfile web
```

Установщик:

1. копирует runtime Relay в `%LOCALAPPDATA%\MultiToolOpenCodeBridgeGlobal`;
2. регистрирует плагин `worker.mjs` в `%USERPROFILE%\.config\gigatool\opencode.json`;
3. создаёт локальный ключ `local.key` (если его ещё нет);
4. добавляет провайдера `multitool-relay` в
   `%USERPROFILE%\.dsh\profiles\<profile>\cordis.patch.yml`;
5. сохраняет ключ под именем `MULTITOOL_RELAY_KEY` в
   `%USERPROFILE%\.dsh\.credentials.yaml` (в конфиге хранится только ссылка).

Затем **полностью перезапустите MultiTool Desktop** (не сворачивайте, а
закройте и откройте снова) и откройте DeepSeek Harness. Плагин загружается
при старте MultiTool и сам поднимает локальный мост на `127.0.0.1:37923`.

## Первый запрос

В DeepSeek Harness откройте нужный workspace, выберите в настройках модели
провайдера **MultiTool Relay** и модель **MultiTool DeepSeek V4.1 Flash**
(или другую из четырёх). Отправьте короткий запрос без инструментов:

> Ответь только числом: 17 + 25. Не используй инструменты.

Ответ `42` подтверждает, что запрос прошёл через Relay. Это реальный запрос и
он расходует лимит MultiTool.

## Что настраивается

> В профиль DSH добавляется только проверенная модель **DeepSeek V4.1 Flash**.
> Relay API по-прежнему знает четыре id, но в текущей версии MultiTool Desktop
> `deepseek-v4-flash` и `gigachat-4` отсутствуют в каталоге, а провайдер
> GigaChat 4 MoA возвращает 404 от `gigachat.sberdevices.ru`. Поэтому в DSH
> остальные модели не предлагаются, чтобы не приводить к ошибке запроса.

| Поле | Значение |
|---|---|
| Provider id | `multitool-relay` |
| API | OpenAI Chat Completions (`openai-completions`) |
| Base URL | `http://127.0.0.1:37923/v1` |
| Credential ref | `MULTITOOL_RELAY_KEY` |
| Модель DSH | `deepseek-v4.1-flash` (проверена с текущим MultiTool Desktop) |
| Контекст | 512000 токенов |
| Максимум ответа | 8192 токена |
| Уровень рассуждений | `max` (`X-MultiTool-Variant: max`) |

## Проверка

Без расхода лимита:

```powershell
.\install.cmd -DSH -Doctor
dsh --dump-config | Select-String 'multitool-relay|deepseek-v4.1-flash'
```

`-Doctor` проверяет регистрацию плагина, наличие провайдера в профиле DSH,
совпадение ключа в `.credentials.yaml` с `local.key` и каталог `/v1/models`
моста. `-Live` отправляет реальный короткий запрос и расходует лимит:

```powershell
.\install.cmd -DSH -Doctor -Live
```

Состояние моста в любой момент: `.\install.cmd -Status`.

## DSH-native: сессии, стриминг и контекст

- Relay узнаёт DSH по заголовку `X-DSH-Native: 1` (установщик добавляет его в
  профиль DSH). Сессия ключуется по `X-DSH-Session-ID` либо по хешу
  `client + system + первый запрос`; шаги продолжают одну нативную сессию
  OpenCode и передают только новые сообщения (дельту).
- SSE для DSH-native: `reasoning_content` стримится по мере рассуждений;
  при наличии инструментов текст приходит финальным чанком, `tool_calls` —
  первым чанком с `id`/именем и затем фрагментами `arguments` по 1024 символа;
  `usage` отправляется в конце даже без `stream_options.include_usage`.
- Вызовы инструментов: для DeepSeek (формат DSML) и GigaChat 4 MoA (GCML)
  модель просят вернуть нативный вызов; JSON `{"call": ...}` остаётся
  fallback при ошибке формата (guided retry в той же сессии).
- Контекст: tool-результаты длиннее `MT_TOOL_RESULT_CHARS` (8000) урезаются
  в промпте; при сборке полного запроса история длиннее `MT_HISTORY_CHARS`
  (240000) срезается до последних `MT_HISTORY_KEEP` (16) сообщений от
  ближайшей реплики пользователя. TTL сессии — `MT_SESSION_TTL_MS`
  (7 дней).
- Reasoning: установщик по-прежнему задаёт `X-MultiTool-Variant: max`, но
  на рутинных шагах (продолжение после результата инструмента) Relay
  снижает `max → high → medium`; отключается `MT_ROUTINE_REASONING=0`.
- Восстановление: при `dispatch_accepted` один раз повторяется только
  текущий шаг (`MT_PROMPT_MAX_RETRIES`, `MT_PROMPT_RETRY_DELAY_MS`); если
  шлюз не ответил — `UPSTREAM_GATEWAY`. Состояние нативной сессии при таком
  сбое сохраняется; полный повтор контекста запускается только при ошибке
  формата/пустом выводе или исчезнувшей сессии.

## Ограничения

- Relay не реализует `/v1/responses`; DSH использует `openai-completions`.
- При наличии инструментов текст ответа не стримится по токенам — уходит
  финальным чанком (иначе нельзя безопасно проверить аргументы и повторить
  формат). Потоково идут `reasoning_content` и (без инструментов) текст.
- В интерфейсе DSH переключателя уровня рассуждений нет. Установщик задаёт
  режим `max` статическим заголовком `X-MultiTool-Variant: max`;
  автоматическое снижение на рутинных шагах описано выше.
- Relay принимает не более 128 инструментов и имена инструментов до 64
  символов. Если MCP-каталог DSH больше, запрос может получить ошибку 400 —
  отключите лишние MCP-серверы или включите для них `toolLoading: on-demand`.
- Уровень `X-MultiTool-Variant` Relay берёт из HTTP-заголовка; в DSH его можно
  задать только на отдельном маршруте через `headers`, а не полем
  `reasoning_effort`.
- Мост принимает до 4 запросов в очереди и выполняет до 2 одновременно.
- Это локальный интерфейс. Не открывайте порт 37923 наружу и не передавайте
  `local.key`.

## Обновление, откат и удаление

Повторите `.\install.cmd -Target DSH` для обновления.

```powershell
.\install.cmd -DSH -Rollback    # откатить последнюю установку
.\install.cmd -DSH -Uninstall   # убрать провайдер DSH и плагин
.\install.cmd -DSH -Uninstall -Purge  # плюс удалить runtime Relay
```

Откат восстанавливает `cordis.patch.yml`, `.credentials.yaml` и
`~/.config/gigatool/opencode.json` из журнала установщика. После отката или
удаления перезапустите MultiTool и DeepSeek Harness.
