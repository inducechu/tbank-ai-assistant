import argparse
import asyncio
import sys
import threading
from pathlib import Path
from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

load_dotenv()

from core.reminder_worker import run_worker
from interfaces.cli import main as run_cli
from interfaces.tg_bot import configuration_error
from interfaces.tg_bot import main as run_tg


def start_background_worker(interval_seconds: int = 15) -> threading.Thread:
    t = threading.Thread(
        target=run_worker,
        kwargs={"interval_seconds": interval_seconds},
        daemon=True,
        name="reminder-worker",
    )
    t.start()
    return t


def start_background_tg() -> threading.Thread:
    def _runner() -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(run_tg(handle_signals=False))
        finally:
            loop.close()

    t = threading.Thread(target=_runner, daemon=True, name="tg-bot")
    t.start()
    return t


def main() -> None:
    parser = argparse.ArgumentParser(description="Единая точка запуска ассистента «ОГРЫЗОК»")
    parser.add_argument(
        "mode",
        nargs="?",
        default="both",
        choices=["cli", "tg", "both"],
        help="Режим запуска: cli, tg или both (оба интерфейса сразу)",
    )
    parser.add_argument("--interval", type=int, default=15, help="Интервал проверки напоминаний (сек)")
    args = parser.parse_args()
    if args.interval < 1:
        parser.error("--interval должен быть положительным числом секунд.")

    tg_error = configuration_error() if args.mode != "cli" else None
    if args.mode == "tg" and tg_error:
        parser.error(tg_error)

    start_background_worker(interval_seconds=args.interval)

    if args.mode == "tg":
        asyncio.run(run_tg(handle_signals=True))
    elif args.mode == "cli":
        run_cli()
    else:
        if tg_error:
            print(f"Telegram отключён. {tg_error}", file=sys.stderr)
        else:
            start_background_tg()
        run_cli()


if __name__ == "__main__":
    main()
