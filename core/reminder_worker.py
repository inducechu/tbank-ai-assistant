import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.config import DB_PATH, telegram_owner_id
from skills.reminders.tool import claim_due, finish


def send_telegram_reminder(text: str) -> bool:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = telegram_owner_id()
    if not token or chat_id is None:
        return False

    proxy = os.getenv("TELEGRAM_PROXY", "").strip() or None
    try:
        with httpx.Client(proxy=proxy, timeout=12) as client:
            response = client.post(
                f"https://api.telegram.org/bot{token}/sendMessage",
                json={"chat_id": chat_id, "text": f"⏰ Напоминание от «ОГРЫЗКА»:\n{text}"},
            )
            response.raise_for_status()
            return response.json().get("ok") is True
    except Exception as exc:
        # URL запроса Telegram содержит токен, поэтому содержимое исключения не логируем.
        print(json.dumps({"event": "reminder.telegram_error", "error": type(exc).__name__}))
        return False


def poll_once() -> list[int]:
    if not DB_PATH.exists():
        return []
    delivered = []
    for _ in range(10):
        row = claim_due(datetime.now(timezone.utc))
        if row is None:
            break
        reminder_id, text, due_at, attempts, repeat, claim = row
        has_telegram = bool(os.getenv("TELEGRAM_BOT_TOKEN", "").strip() and telegram_owner_id())
        if has_telegram:
            sent = send_telegram_reminder(text)
        else:
            print(f"\n⏰ Напоминание #{reminder_id}: {text}", flush=True)
            sent = True
        finish(reminder_id, claim, sent, datetime.now(timezone.utc), due_at, attempts, repeat)
        if sent:
            delivered.append(reminder_id)
        print(json.dumps({"event": "reminder.delivery", "id": reminder_id, "sent": sent}))
    return delivered


def run_worker(interval_seconds: int = 15) -> None:
    while True:
        try:
            poll_once()
        except Exception as exc:
            print(json.dumps({"event": "reminder.worker_error", "error": type(exc).__name__}))
        time.sleep(interval_seconds)


if __name__ == "__main__":
    run_worker()
