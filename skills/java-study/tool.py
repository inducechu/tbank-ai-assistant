import re
import sys
from datetime import datetime
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
NOTES_DIR = ROOT_DIR / "workspace" / "notes"


def slugify(text: str) -> str:
    slug = re.sub(r"[^\w-]+", "_", text.strip().lower()).strip("_")
    return slug[:60] or "java_note"


def save_note(topic: str, body: str) -> Path:
    folder = NOTES_DIR.resolve()
    if not folder.is_relative_to((ROOT_DIR / "workspace").resolve()):
        raise ValueError("Каталог конспектов должен находиться в workspace.")
    folder.mkdir(parents=True, exist_ok=True)
    path = (folder / f"{slugify(topic)}.md").resolve()
    if not path.is_relative_to(folder):
        raise ValueError("Файл конспекта должен находиться в каталоге конспектов.")
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    entry = f"\n## {topic} ({stamp})\n\n{body.strip()}\n"
    with open(path, "a", encoding="utf-8") as f:
        if f.tell() == 0:
            f.write(f"# Конспект: {topic}\n")
        f.write(entry)
    return path


def list_notes() -> str:
    if not NOTES_DIR.exists():
        return "Конспектов пока нет."
    files = sorted(NOTES_DIR.glob("*.md"))
    if not files:
        return "Конспектов пока нет."
    return "\n".join(f"- {p.name}" for p in files)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Использование: python3 tool.py [save <topic> <body> | list]")
        sys.exit(1)
    cmd = sys.argv[1]
    if cmd == "save" and len(sys.argv) >= 4:
        out = save_note(sys.argv[2], sys.argv[3])
        print(f"Сохранено в {out}")
    elif cmd == "list":
        print(list_notes())
    else:
        print("Неверные аргументы для java_study.")
