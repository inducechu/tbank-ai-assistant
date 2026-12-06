import os
import sys
from pathlib import Path
from dotenv import load_dotenv

if hasattr(sys.stdin, "reconfigure"):
    sys.stdin.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

load_dotenv()

from core.queue import submit_task_sync

AGENT_NAME = os.getenv("AGENT_NAME", "ОГРЫЗОК")


def main() -> None:
    print(f"=== {AGENT_NAME} CLI запущен (введите 'exit' для выхода) ===")
    while True:
        try:
            raw_input = input("\nВы: ")
            user_input = raw_input.encode("utf-8", errors="replace").decode("utf-8").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nДо связи!")
            break

        if not user_input:
            continue
        if user_input.lower() in {"exit", "quit", "выход"}:
            print("До связи!")
            break

        reply = submit_task_sync(user_input, user_id="owner")
        print(f"\n{AGENT_NAME}: {reply}")


if __name__ == "__main__":
    main()