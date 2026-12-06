import argparse
import json
import sqlite3
import sys
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from core.config import APP_TIMEZONE, DB_PATH, ROOT_DIR

CAL_FILE = ROOT_DIR / "data" / "calendars.json"
VALID_CALS = ("work", "study")


def _dt(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=APP_TIMEZONE)


@contextmanager
def _events():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(DB_PATH, timeout=15)) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        already = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='calendar_events'").fetchone()
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS calendar_events (
                id INTEGER PRIMARY KEY,
                calendar TEXT NOT NULL,
                title TEXT NOT NULL,
                start TEXT NOT NULL,
                end TEXT NOT NULL
            )
            """
        )
        if not already and CAL_FILE.is_file():
            legacy = json.loads(CAL_FILE.read_text(encoding="utf-8"))
            for name in VALID_CALS:
                conn.executemany(
                    "INSERT INTO calendar_events(calendar,title,start,end) VALUES(?,?,?,?)",
                    [(name, item["title"], _dt(item["start"]).isoformat(), _dt(item["end"]).isoformat())
                     for item in legacy.get(name, [])],
                )
        yield conn


def add_event(calendar: str, title: str, start: str, end: str) -> str:
    if calendar not in VALID_CALS:
        raise ValueError("Поддерживаются календари work и study.")
    if not title.strip() or len(title) > 250:
        raise ValueError("Название должно содержать от 1 до 250 символов.")
    beginning, ending = _dt(start), _dt(end)
    if ending <= beginning:
        raise ValueError("Время окончания должно быть позже времени начала.")
    with _events() as conn:
        event_id = conn.execute(
            "INSERT INTO calendar_events(calendar,title,start,end) VALUES(?,?,?,?)",
            (calendar, title, beginning.isoformat(), ending.isoformat()),
        ).lastrowid
    return f"[{calendar}] Добавлено #{event_id}: {title} ({beginning.isoformat()} — {ending.isoformat()})"


def _read_events():
    with _events() as conn:
        rows = conn.execute("SELECT id, calendar, title, start, end FROM calendar_events").fetchall()
    return sorted(((i, cal, name, _dt(start), _dt(end)) for i, cal, name, start, end in rows), key=lambda row: row[3])


def list_events(calendar: str = "all") -> str:
    if calendar not in {*VALID_CALS, "all"}:
        raise ValueError("Поддерживаются календари work, study и all.")
    lines = [
        f"- [{cal}] #{i} | {start.astimezone(APP_TIMEZONE).isoformat(timespec='minutes')} — "
        f"{end.astimezone(APP_TIMEZONE).isoformat(timespec='minutes')} | {title}"
        for i, cal, title, start, end in _read_events()
        if calendar in {cal, "all"}
    ]
    return "\n".join(lines[:50]) or "Событий нет."


def conflicts() -> str:
    records = _read_events()
    lines = []
    for _, work_cal, work_title, work_start, work_end in records:
        if work_cal != "work":
            continue
        for _, study_cal, study_title, study_start, study_end in records:
            if study_cal == "study" and max(work_start, study_start) < min(work_end, study_end):
                lines.append(f"- Конфликт: [work] «{work_title}» и [study] «{study_title}»")
                if len(lines) == 30:
                    return "\n".join(lines)
    return "\n".join(lines) or "Пересечений между календарями work и study не найдено."


def main() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    add = sub.add_parser("add")
    add.add_argument("calendar", choices=VALID_CALS)
    for field in ("title", "start", "end"):
        add.add_argument(field)
    listing = sub.add_parser("list")
    listing.add_argument("--cal", choices=VALID_CALS, default="all")
    sub.add_parser("conflicts")
    args = parser.parse_args()
    if args.cmd == "add":
        print(add_event(args.calendar, args.title, args.start, args.end))
    elif args.cmd == "list":
        print(list_events(args.cal))
    else:
        print(conflicts())


if __name__ == "__main__":
    main()
