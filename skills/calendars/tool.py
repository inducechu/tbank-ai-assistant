import argparse
import json
from datetime import datetime
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
CAL_FILE = ROOT_DIR / "data" / "calendars.json"
VALID_CALS = ("work", "study")


def load_data() -> dict[str, list[dict]]:
    if not CAL_FILE.exists():
        return {"work": [], "study": []}
    data = json.loads(CAL_FILE.read_text(encoding="utf-8"))
    for k in VALID_CALS:
        data.setdefault(k, [])
    return data


def save_data(data: dict[str, list[dict]]) -> None:
    CAL_FILE.parent.mkdir(parents=True, exist_ok=True)
    CAL_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_add = sub.add_parser("add")
    p_add.add_argument("calendar", choices=VALID_CALS)
    p_add.add_argument("title")
    p_add.add_argument("start")
    p_add.add_argument("end")

    p_list = sub.add_parser("list")
    p_list.add_argument("--cal", choices=VALID_CALS, default=None)

    sub.add_parser("conflicts")

    args = parser.parse_args()
    data = load_data()

    if args.cmd == "add":
        start_dt = datetime.fromisoformat(args.start)
        end_dt = datetime.fromisoformat(args.end)
        if end_dt <= start_dt:
            raise ValueError("Время окончания должно быть позже времени начала.")
        events = data[args.calendar]
        next_id = max([e.get("id", 0) for e in events], default=0) + 1
        ev = {
            "id": next_id,
            "title": args.title,
            "start": start_dt.isoformat(timespec="minutes"),
            "end": end_dt.isoformat(timespec="minutes"),
        }
        events.append(ev)
        events.sort(key=lambda x: x["start"])
        save_data(data)
        print(f"[{args.calendar}] Добавлено #{next_id}: {ev['title']} ({ev['start']} — {ev['end']})")

    elif args.cmd == "list":
        cals = [args.cal] if args.cal else list(VALID_CALS)
        for c in cals:
            print(f"=== Календарь: {c} ===")
            if not data[c]:
                print("  (событий нет)")
            for e in data[c]:
                print(f"  #{e['id']} | {e['start']} — {e['end']} | {e['title']}")

    elif args.cmd == "conflicts":
        found = False
        for w in data["work"]:
            w_s, w_e = datetime.fromisoformat(w["start"]), datetime.fromisoformat(w["end"])
            for s in data["study"]:
                s_s, s_e = datetime.fromisoformat(s["start"]), datetime.fromisoformat(s["end"])
                if max(w_s, s_s) < min(w_e, s_e):
                    found = True
                    print(
                        f"Конфликт: [work] '{w['title']}' ({w['start']}—{w['end']}) "
                        f"пересекается с [study] '{s['title']}' ({s['start']}—{s['end']})"
                    )
        if not found:
            print("Пересечений между календарями work и study не найдено.")


if __name__ == "__main__":
    main()