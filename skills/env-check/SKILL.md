---
name: env-check
description: Проверка окружения Linux bash, PowerShell 7+ и Python внутри песочницы.
---
# Инструкция по проверке
1. Запусти скрипт `/skills/env-check/scripts/info.py` через `run_shell` (`shell="bash"`).
2. Проверь версию PowerShell через `run_shell` (`shell="pwsh"`, команда `$PSVersionTable.PSVersion.ToString()`).
3. Выведи пользователю краткий отчёт по обеим оболочкам.
