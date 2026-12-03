import sqlite3
import time
from datetime import datetime
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
DB_PATH = ROOT_DIR / "data" / "ogryzok.db"
OUTBOX_PATH = ROOT_DIR / "data" / "reminders_outbox.log"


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
            line = f"[{datetime.now().isoformat(timespec='seconds')}] (#{rid}, user={uid}, due={due_at}) {text}\n"
            with open(OUTBOX_PATH, "a", encoding="utf-8") as f:
                f.write(line)
            print(f"[REMINDER] {line.strip()}")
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