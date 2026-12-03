---
name: calendars
description: Работа с двумя календарями (work и study): добавление событий, просмотр расписания и поиск пересечений.
---

# Навык Dual Calendars

Доступны два календаря: `work` и `study` (файл `data/calendars.json`).
Команды через `skills/calendars/tool.py`:
- Добавить событие: `python3 skills/calendars/tool.py add <work|study> "Название" "2026-12-03T14:00" "2026-12-03T15:00"`
- Список событий: `python3 skills/calendars/tool.py list [--cal work|study]`
- Проверить пересечения между календарями: `python3 skills/calendars/tool.py conflicts`