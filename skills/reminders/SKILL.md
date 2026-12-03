---
name: reminders
description: Создание, просмотр и отметка выполненных напоминаний с поддержкой фонового воркера.
---

# Навык Reminders

Управление напоминаниями через `skills/reminders/tool.py`:
- Добавить (через N минут или ISO-время): `python3 skills/reminders/tool.py add "Текст" --in-minutes 10` или `--at "2026-12-03T18:00:00"`
- Список активных: `python3 skills/reminders/tool.py list`
- Отметить выполненным: `python3 skills/reminders/tool.py done <id>`