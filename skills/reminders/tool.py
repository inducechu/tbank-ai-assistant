import argparse
import sqlite3
import sys
from datetime import datetime, timedelta
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
DB_PATH = ROOT_DIR / "data" / "ogryzok.db"


def ensure_table(conn: sqlite3.Connection) -> None:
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
    conn.commit()


def add_reminder(text: str, due_dt: datetime, user_id: str = "owner") -> int:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    try:
        ensure_table(conn)
        cur = conn.execute(
            "INSERT INTO reminders (user_id, text, due_at, delivered, created_at) VALUES (?, ?, ?, 0, ?)",
            (user_id, text, due_dt.isoformat(), datetime.now().isoformat()),
        )
        conn.commit()
        return int(cur.lastrowid)
    finally:
        conn.close()


def list_reminders(include_delivered: bool = False) -> str:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    try:
        ensure_table(conn)
        sql = "SELECT id, text, due_at, delivered FROM reminders"
        if not include_delivered:
            sql += " WHERE delivered = 0"
        sql += " ORDER BY due_at ASC"
        rows = conn.execute(sql).fetchall()
        if not rows:
            return "Активных напоминаний нет."
        return "\n".join(
            f"#{r[0]} | {r[2]} | {'доставлено' if r[3] else 'ожидает'} | {r[1]}" for r in rows
        )
    finally:
        conn.close()


def mark_done(reminder_id: int) -> str:
    conn = sqlite3.connect(DB_PATH)
    try:
        ensure_table(conn)
        conn.execute("UPDATE reminders SET delivered = 1 WHERE id = ?", (reminder_id,))
        conn.commit()
        return f"Напоминание #{reminder_id} отмечено выполненным."
    finally:
        conn.close()


def main() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_add = sub.add_parser("add")
    p_add.add_argument("text")
    p_add.add_argument("--in-minutes", type=int, default=None)
    p_add.add_argument("--at", type=str, default=None)

    p_list = sub.add_parser("list")
    p_list.add_argument("--all", action="store_true")

    p_done = sub.add_parser("done")
    p_done.add_argument("id", type=int)

    args = parser.parse_args()
    if args.cmd == "add":
        if args.at:
            due = datetime.fromisoformat(args.at)
        elif args.in_minutes is not None:
            due = datetime.now() + timedelta(minutes=args.in_minutes)
        else:
            due = datetime.now() + timedelta(minutes=15)
        rid = add_reminder(args.text, due)
        print(f"Создано напоминание #{rid} на {due.isoformat(timespec='seconds')}: {args.text}")
    elif args.cmd == "list":
        print(list_reminders(include_delivered=args.all))
    elif args.cmd == "done":
        print(mark_done(args.id))


if __name__ == "__main__":
    main()