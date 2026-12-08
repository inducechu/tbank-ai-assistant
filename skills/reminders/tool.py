import argparse
import sqlite3
import sys
import uuid
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from core.config import APP_TIMEZONE, DB_PATH


def utc_time(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=APP_TIMEZONE)
    return value.astimezone(timezone.utc).isoformat(timespec="microseconds")


@contextmanager
def _transaction():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(DB_PATH, timeout=15)) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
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
        columns = {row[1] for row in conn.execute("PRAGMA table_info(reminders)")}
        additions = {
            "claim_token": "TEXT",
            "lease_until": "TEXT",
            "next_attempt_at": "TEXT",
            "attempts": "INTEGER NOT NULL DEFAULT 0",
            "repeat_minutes": "INTEGER",
        }
        for name, kind in additions.items():
            if name not in columns:
                conn.execute(f"ALTER TABLE reminders ADD COLUMN {name} {kind}")
        if "claim_token" not in columns:
            for reminder_id, due in conn.execute("SELECT id, due_at FROM reminders").fetchall():
                try:
                    converted = utc_time(datetime.fromisoformat(due))
                except (TypeError, ValueError):
                    continue
                conn.execute("UPDATE reminders SET due_at = ? WHERE id = ?", (converted, reminder_id))
        yield conn


def add_reminder(
    text: str, due_dt: datetime, user_id: str = "owner", repeat_minutes: int | None = None,
) -> int:
    if not text.strip() or len(text) > 3500:
        raise ValueError("Текст напоминания должен содержать от 1 до 3500 символов.")
    if repeat_minutes is not None and not 1 <= repeat_minutes <= 525600:
        raise ValueError("Интервал повторения должен быть от 1 минуты до года.")
    with _transaction() as conn:
        cursor = conn.execute(
            "INSERT INTO reminders (user_id, text, due_at, created_at, repeat_minutes) VALUES (?, ?, ?, ?, ?)",
            (user_id, text, utc_time(due_dt), utc_time(datetime.now(timezone.utc)), repeat_minutes),
        )
        return int(cursor.lastrowid)


def schedule(
    text: str, in_minutes: int = 10, at: str | None = None, repeat_minutes: int | None = None,
) -> str:
    if not at and not 0 <= in_minutes <= 525600:
        raise ValueError("Задержка должна быть от 0 минут до года.")
    due = datetime.fromisoformat(at) if at else datetime.now(APP_TIMEZONE) + timedelta(minutes=in_minutes)
    reminder_id = add_reminder(text, due, repeat_minutes=repeat_minutes)
    local_due = datetime.fromisoformat(utc_time(due)).astimezone(APP_TIMEZONE)
    return f"Создано напоминание #{reminder_id} на {local_due.isoformat(timespec='minutes')}: {text}"


def list_reminders(include_delivered: bool = False) -> str:
    with _transaction() as conn:
        sql = "SELECT id, text, due_at, delivered, repeat_minutes FROM reminders WHERE user_id = 'owner'"
        if not include_delivered:
            sql += " AND delivered = 0"
        rows = conn.execute(sql + " ORDER BY due_at ASC").fetchall()
    if not rows:
        return "Напоминаний нет."
    lines = []
    for reminder_id, text, due, delivered, repeat in rows:
        local_due = datetime.fromisoformat(due).astimezone(APP_TIMEZONE)
        status = "завершено" if delivered else "ожидает"
        interval = f", повтор каждые {repeat} мин" if repeat and not delivered else ""
        lines.append(f"#{reminder_id} | {local_due.isoformat(timespec='minutes')} | {status}{interval} | {text}")
    return "\n".join(lines)


def mark_done(reminder_id: int) -> str:
    with _transaction() as conn:
        result = conn.execute(
            """UPDATE reminders SET delivered = 1, claim_token = NULL, lease_until = NULL
               WHERE id = ? AND user_id = 'owner' AND delivered = 0""", (reminder_id,),
        )
        if not result.rowcount:
            return f"Активное напоминание #{reminder_id} не найдено."
    return f"Напоминание #{reminder_id} завершено."


def claim_due(now: datetime) -> tuple | None:
    with _transaction() as conn:
        current = utc_time(now)
        row = conn.execute(
            """
            SELECT id, text, due_at, attempts, repeat_minutes
            FROM reminders
            WHERE delivered = 0 AND user_id = 'owner' AND due_at <= ?
                AND (next_attempt_at IS NULL OR next_attempt_at <= ?)
                AND (lease_until IS NULL OR lease_until <= ?)
            ORDER BY due_at, id LIMIT 1
            """,
            (current, current, current),
        ).fetchone()
        if row is None:
            return None
        token = uuid.uuid4().hex
        conn.execute(
            "UPDATE reminders SET claim_token = ?, lease_until = ? WHERE id = ?",
            (token, utc_time(now + timedelta(seconds=90)), row[0]),
        )
        return (*row, token)


def finish(reminder_id: int, token: str, sent: bool, now: datetime, due_at: str, attempts: int, repeat: int | None) -> None:
    due = datetime.fromisoformat(due_at)
    if sent and repeat:
        delta = timedelta(minutes=repeat)
        due += delta * (max((now - due) // delta, 0) + 1)
    delay = timedelta(seconds=min(15 * (2 ** min(attempts, 8)), 3600))
    with _transaction() as conn:
        conn.execute(
            """
            UPDATE reminders
            SET delivered = ?, due_at = ?, claim_token = NULL, lease_until = NULL,
                next_attempt_at = ?, attempts = ?
            WHERE id = ? AND claim_token = ?
            """,
            (int(sent and not repeat), utc_time(due), None if sent else utc_time(now + delay),
             0 if sent else attempts + 1, reminder_id, token),
        )


def main() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    add = sub.add_parser("add")
    add.add_argument("text")
    add.add_argument("--in-minutes", type=int, default=15)
    add.add_argument("--at")
    add.add_argument("--repeat-minutes", type=int)
    listing = sub.add_parser("list")
    listing.add_argument("--all", action="store_true")
    done = sub.add_parser("done")
    done.add_argument("id", type=int)
    args = parser.parse_args()
    if args.cmd == "add":
        print(schedule(args.text, args.in_minutes, args.at, args.repeat_minutes))
    elif args.cmd == "list":
        print(list_reminders(args.all))
    else:
        print(mark_done(args.id))


if __name__ == "__main__":
    main()
