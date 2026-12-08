# ОГРЫЗОК · персональный ИИ-ассистент

Самодельный цикл нативного tool calling на Python. CLI и Telegram используют общую очередь и историю в SQLite. Модели вызываются через LiteLLM Proxy. Bash и PowerShell выполняются в выделенном контейнере.

## Быстрый старт

**Для Docker** нужны Docker Desktop или Docker Engine и Docker Compose v2.24+. Скопируйте `.env.example` в `.env` командой `cp .env.example .env` или `Copy-Item .env.example .env` в PowerShell.

Заполните `OPENROUTER_API_KEY` и задайте собственный длинный `LITELLM_MASTER_KEY` с префиксом `sk-`. Агент использует master key, если `LITELLM_API_KEY` оставлен пустым. Можно использовать отдельный ключ клиента LiteLLM с доступом к моделям из конфигурации.

**CLI в Docker**

```bash
docker compose run --rm --build bot python -m main cli
```

**Telegram и CLI вместе**

1. Укажите `TELEGRAM_BOT_TOKEN` и числовой `ALLOWED_TG_ID` владельца в `.env`.
2. Выполните `docker compose up -d --build` и отправьте `/start` боту в личном чате.
3. Откройте CLI через `docker compose exec bot python -m main cli`. Диалог, начатый в Telegram, доступен здесь.

Команда `docker compose logs -f bot litellm sandbox` показывает состояние стека. `docker compose down` останавливает сервисы, сохраняя данные. На Linux с UID или GID, отличным от 1000, укажите свой `APP_UID` и `APP_GID` в `.env`, чтобы исполнитель мог записывать в `workspace/`.

**Проверка без ключей**

```bash
python -m venv .venv
# Linux и macOS: source .venv/bin/activate
# PowerShell: .venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
python -m main cli
```

Тесты используют временную базу и подставные ответы сервисов. Локальный CLI работает с OpenAI-совместимым шлюзом из `LITELLM_BASE_URL` и не требует Telegram. Для файлового MCP вне Docker установите Node.js 24+. Первый локальный запуск `npx` загружает закреплённый пакет. В Docker пакет установлен при сборке.

## Возможности

| Сценарий | Настройка |
|---|---|
| Файлы, каталоги, навыки | Рабочие файлы хранятся в `workspace/`. `AGENTS.md` из ближайшей папки имеет приоритет над вышестоящими. `SKILL.md` загружается по запросу, каталог навыков показывает только метаданные. Файловый MCP подключается по stdio. |
| Bash и PowerShell 7 | Compose задаёт внутренний `SANDBOX_URL`. Исполнитель видит рабочую папку и навыки, работает с лимитами и без опубликованного порта. На Windows используется PowerShell 7 из Linux-контейнера Docker Desktop. |
| Поиск в интернете | Инструмент DDGS возвращает ссылки и краткие выдержки. |
| Напоминания | Разовое время или интервал повторения. В Telegram уведомления идут владельцу, без Telegram — выводятся в запущенный CLI. Сбой отправки в Telegram приводит к повтору с задержкой. |
| Календарь | Локальные календари `work` и `study` со списком и конфликтами. `CALDAV_URL`, `CALDAV_USERNAME`, `CALDAV_PASSWORD` и при необходимости `CALDAV_CALENDAR_NAME` подключают чтение и запись личного календаря. |
| Внешнее расписание | `EXTERNAL_ICS_URL` подключает источник iCalendar, например расписание занятий или турнира. Поддерживаются повторяющиеся события. |
| GitHub | Укажите репозиторий в формате `owner/repo`. Для приватных репозиториев и более высоких лимитов укажите `GITHUB_TOKEN` с правами чтения issues. |
| eBay и Etsy | eBay Browse использует `EBAY_CLIENT_ID` и `EBAY_CLIENT_SECRET` либо готовый `EBAY_ACCESS_TOKEN`. Etsy использует `ETSY_API_KEY` в формате заголовка `x-api-key` из кабинета разработчика. Результаты содержат цену, валюту и ссылку. |
| Home Assistant | Настройте `HA_URL`, `HA_TOKEN` и список `HA_ALLOWED_ENTITIES` через запятую. Поддерживаются `light.*` и `switch.*`. Команды владельца имеют вид `/home light.desk status`, `/home light.desk on`, `/home light.desk off`. |

`APP_TIMEZONE` задаёт часовой пояс для дат интерфейса и входных дат без смещения. Напоминания хранят сроки в UTC. При обновлении старого проекта даты без смещения трактуются в `APP_TIMEZONE`, а локальные события однократно импортируются из `data/calendars.json`. Перед заменой файлов сохраните свою папку `data/`.

## Наблюдаемость и демонстрация

- **LiteLLM Admin UI** на `http://localhost:4000/ui` показывает расход и токены при подключённом Postgres. `gateway/litellm_config.yaml` задаёт модель чата, резервный маршрут и глобальный лимит в 5 USD в сутки.
- **Phoenix** на `http://localhost:6006` принимает OTLP-трассы. Один запрос связывает шаг чата, эмбеддинги, суммаризацию и инструменты. Логи агента содержат тип события, trace ID и токены без содержимого диалога.
- **Для защиты** начните диалог в Telegram, продолжите в CLI и выполните файловый вызов MCP. Затем запустите `pwd` в Bash и проверку версии `$PSVersionTable.PSVersion` в PowerShell через самого агента. Покажите сводку длинного диалога, тестовое напоминание и одну настроенную внешнюю интеграцию. Закончите трассой запроса и записью об использовании токенов.

Статусы проверок и границы проверки приведены в `REPORT.md`.
