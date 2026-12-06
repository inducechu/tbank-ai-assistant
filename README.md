# 🤖 ИИ-ассистент «ОГРЫЗОК»

Автономный персональный ИИ-ассистент на Python 3.14 с самодельным ядром и нативным tool calling (без тяжёлых агентских фреймворков). Все вызовы моделей проходят через единый шлюз **LiteLLM Proxy** с учётом токенов в **PostgreSQL** и трассировкой в **Arize Phoenix**, а выполнение кода и shell-команд изолировано в отдельном Docker-контейнере **Sandbox**.

---

## Возможности и архитектура

* **Единый LLM-шлюз (`LiteLLM Proxy + PostgreSQL`):** маршрутизация запросов к чат-моделям и моделям эмбеддингов (`default-embed`), фолбэки при ошибках `429`/`5xx`, контроль расходов и логирование запросов.
* **Гибридная долговременная память (`Embeddings + SQLite FTS5`):** сохраняет факты о пользователе (`remember_fact`) в виде векторных эмбеддингов и полнотекстового индекса, объединяя косинусное сходство и поиск по ключевым словам (`recall_facts`). Поддерживает автоматическое сжатие контекста (`compaction`) при длинных диалогах.
* **Два синхронизированных интерфейса (`Telegram + CLI`):** работают поверх общей базы данных `data/ogryzok.db` и единой очереди задач — диалог, начатый в Telegram, можно продолжить в консоли и наоборот.
* **Изолированная песочница (`ogryzok-sandbox`):** shell-команды агента в Docker выполняются строго внутри отдельного контейнера с ограничением ресурсов (`512 MB` RAM, `1.0` CPU), а при локальном запуске — через PowerShell 7+ (`pwsh`) или `bash`.
* **Файлы, MCP и стандарты (`AGENTS.md` / `SKILL.md`):**
    * Подключение к MCP-серверу файловой системы (`@modelcontextprotocol/server-filesystem`) в директории `workspace/`.
    * Поддержка инструкций проекта из `AGENTS.md` и прогрессивной загрузки навыков из `skills/*/SKILL.md`.
    * Иерархическое чтение дерева каталогов.
* **Умные напоминания и календари:** фоновый воркер отправляет пуш-уведомления в Telegram по расписанию; поддерживаются раздельные календари (`work` и `study`) и веб-поиск (`ddgs`).
* **Наблюдаемость (`Arize Phoenix`):** трассировка всех шагов агента, вызовов инструментов и задержек LLM по протоколу OpenTelemetry (`http://localhost:6006`).

---

## Быстрый старт через Docker Compose

### 1. Требования
* Установленный **Docker** и **Docker Compose** (Docker Desktop на Windows/macOS или `docker-compose-plugin` на Linux).
* API-ключ от [OpenRouter](https://openrouter.ai/).
* Токен Telegram-бота от [@BotFather](https://t.me/BotFather) и ваш числовой Telegram ID (можно узнать у [@userinfobot](https://t.me/userinfobot)).

### 2. Клонирование и создание `.env`
Клонируйте репозиторий и создайте файл `.env` в корне проекта:
```bash
git clone git@github.com:inducechu/tbank-ai-assistant.git
cd tbank-ai-assistant
nano .env
```

Вставьте в `.env` следующую конфигурацию и подставьте свои ключи:
```env
# Ключ от OpenRouter ([https://openrouter.ai/](https://openrouter.ai/))
OPENROUTER_API_KEY=sk-or-v1-...

# Настройки шлюза LiteLLM (можно оставить по умолчанию)
LITELLM_MASTER_KEY=sk-ogryzok-local-123
LITELLM_API_KEY=sk-ogryzok-local-123
LITELLM_MODEL=default-llm
LITELLM_EMBED_MODEL=default-embed

# Настройки Telegram-бота (@BotFather и @userinfobot)
TELEGRAM_BOT_TOKEN=123456:ABC-DEF...

# Опционально: SOCKS5/HTTP прокси для Telegram и веб-поиска
# (для локального прокси на хосте из Docker используйте host.docker.internal)
TELEGRAM_PROXY=

# Название ассистента
AGENT_NAME=ОГРЫЗОК
```

### 3. Сборка и запуск
Запустите весь стек сервисов (`bot`, `litellm`, `postgres`, `phoenix`, `sandbox`):
```bash
docker compose up -d --build
```

После запуска:
1. Откройте вашего бота в Telegram и отправьте `/start` (бот запомнит `chat_id` для фоновых напоминаний).
2. Дашборд трейсинга **Arize Phoenix** доступен в браузере по адресу: `http://localhost:6006`.

---

## Управление и работа с интерфейсами

* **Подключиться к консольному интерфейсу (CLI) поверх общей базы:**
  ```bash
  docker compose exec -it bot python3 -m main cli
  ```
* **Посмотреть логи бота и воркера напоминаний:**
  ```bash
  docker compose logs -f bot
  ```
* **Посмотреть логи LLM-шлюза:**
  ```bash
  docker compose logs -f litellm
  ```
* **Проверить статус всех контейнеров:**
  ```bash
  docker compose ps
  ```
* **Пересобрать после изменения кода или `.env`:**
  ```bash
  docker compose up -d --build
  ```
* **Остановить все сервисы:**
  ```bash
  docker compose down
  ```

---

## Локальный запуск без Docker (Linux / WSL / macOS / Windows)

1. Установите **Python 3.12+** и **Node.js 18+** (для работы MCP-сервера файлов).
2. Создайте виртуальное окружение и установите зависимости:
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   pip install "litellm[proxy]"
   ```
3. Создайте `.env` по шаблону выше.
4. В первом терминале запустите шлюз LiteLLM:
   ```bash
   source .venv/bin/activate
   set -a && source .env && set +a
   litellm --config gateway/litellm_config.yaml --port 4000
   ```
5. Во втором терминале запустите ассистента (доступные режимы: `cli`, `tg`, `both`):
   ```bash
   source .venv/bin/activate
   python3 -m main both
   ```

---

## Структура проекта

```text
tbank-ai-assistant/
├── core/                   # Ядро агента, нативный tool calling, compaction, загрузчик AGENTS.md/SKILL.md
├── gateway/                # Конфигурация LiteLLM Proxy (чат-модели и default-embed)
├── interfaces/             # Telegram-бот (aiogram) и консольный интерфейс (CLI)
├── memory/                 # SQLite-хранилище, векторные эмбеддинги и FTS5-поиск
├── sandbox/                # Dockerfile изолированной песочницы для выполнения кода
├── skills/                 # Навыки в формате SKILL.md, shell-инструмент, календари, веб-поиск
├── workers/                # Фоновый воркер проверки и отправки напоминаний
├── workspace/              # Рабочая директория агента (доступна для MCP и sandbox)
├── data/                   # База данных ogryzok.db и служебные файлы
├── AGENTS.md               # Системные правила поведения агента в проекте
├── docker-compose.yml      # Оркестрация bot, sandbox, litellm, postgres и phoenix
├── Dockerfile              # Сборка образа бота с Python 3.14, Node.js и Docker CLI
└── main.py                 # Единая точка входа
```