---
name: calendars
description: Локальные календари work и study, поиск пересечений, личный календарь CalDAV и внешнее расписание ICS.
---

- `skill_calendar_add`, `skill_calendar_list` и `skill_calendar_conflicts` работают с локальными календарями.
- `personal_calendar` показывает личный календарь CalDAV. `add_personal_event` добавляет событие по явной просьбе владельца.
- `external_calendar` читает настроенный календарь ICS. Уточни число дней и обозначь источник.
- Передавай даты в ISO 8601. Даты без смещения трактуются в настроенном часовом поясе.
