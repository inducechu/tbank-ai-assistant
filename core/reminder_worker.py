import os
import sqlite3
import time
from datetime import datetime
from pathlib import Path

import httpx
from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parent.parent
load_dotenv(ROOT_DIR / ".env")

DB_PATH = ROOT_DIR / "data" / "ogryzok.db"
OUTBOX_PATH = ROOT_DIR / "data" / "reminders_outbox.log"
CHAT_ID_FILE = ROOT_DIR / "data" / "tg_chat_id.txt"


def _get_target_chat_id() -> str:
    env_id = os.getenv("ALLOWED_TG_ID", "").strip()
    if env_id:
        return env_id
    if CHAT_ID_FILE.exists():
        return CHAT_ID_FILE.read_text(encoding="utf-8").strip()
    return ""


def send_telegram_reminder(text: str) -> bool:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = _get_target_chat_id()
    if not token or not chat_id:
        print("[REMINDER TG ERR] Не задан TELEGRAM_BOT_TOKEN или chat_id (ALLOWED_TG_ID / data/tg_chat_id.txt)")
        return False

    proxy = os.getenv("TELEGRAM_PROXY", "").strip() or None
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    try:
        with httpx.Client(proxy=proxy, timeout=15.0) as client:
            resp = client.post(
                url,
                json={
                    "chat_id": chat_id,
                    "text": f"⏰ Напоминание от «ОГРЫЗКА»:\n{text}",
                },
            )
            resp.raise_for_status()
            return True
    except Exception as exc:
        print(f"[REMINDER TG ERR] {exc}")
        return False


def poll_once() -> list[tuple[int, str, str]]:
    if not DB_PATH.exists():
        return []
    conn = sqlite3.connect(DB_PATH)
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS reminders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id TEXT NOT NULL DEFAULT 'owner',
                text TEXT NOT NULL,
                due_at TEXT NOT NULL,
                delivered INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            )
            """
        )
        now_iso = datetime.now().isoformat()
        due_rows = conn.execute(
            "SELECT id, user_id, text, due_at FROM reminders WHERE delivered = 0 AND due_at <= ? ORDER BY due_at ASC",
            (now_iso,),
        ).fetchall()

        triggered: list[tuple[int, str, str]] = []
        OUTBOX_PATH.parent.mkdir(parents=True, exist_ok=True)
        for rid, uid, text, due_at in due_rows:
            conn.execute("UPDATE reminders SET delivered = 1 WHERE id = ?", (rid,))
            tg_sent = send_telegram_reminder(text)
            line = (
                f"[{datetime.now().isoformat(timespec='seconds')}] "
                f"(#{rid}, user={uid}, due={due_at}, tg={tg_sent}) {text}\n"
            )
            with open(OUTBOX_PATH, "a", encoding="utf-8") as f:
                f.write(line)
            print(f"\n[REMINDER] {line.strip()}")
            triggered.append((rid, uid, text))

        conn.commit()
        return triggered
    finally:
        conn.close()


def run_worker(interval_seconds: int = 15) -> None:
    print(f"=== Фоновый воркер напоминаний запущен (интервал {interval_seconds}с) ===")
    while True:
        try:
            poll_once()
        except Exception as exc:
            print(f"[REMINDER WORKER ERR] {exc}")
        time.sleep(interval_seconds)


if __name__ == "__main__":
    run_worker()