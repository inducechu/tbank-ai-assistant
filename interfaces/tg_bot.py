import asyncio
import os
import sys
from pathlib import Path
from aiogram import Bot, Dispatcher, types
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.filters import CommandStart
from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

load_dotenv()

from core.queue import submit_task

AGENT_NAME = os.getenv("AGENT_NAME", "ОГРЫЗОК")
BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
ALLOWED_TG_ID = os.getenv("ALLOWED_TG_ID", "").strip()
TELEGRAM_PROXY = os.getenv("TELEGRAM_PROXY", "").strip()
CHAT_ID_FILE = ROOT_DIR / "data" / "tg_chat_id.txt"

dp = Dispatcher()


def _save_owner_chat_id(chat_id: int) -> None:
    CHAT_ID_FILE.parent.mkdir(parents=True, exist_ok=True)
    CHAT_ID_FILE.write_text(str(chat_id), encoding="utf-8")


@dp.message(CommandStart())
async def cmd_start(message: types.Message) -> None:
    if message.from_user and ALLOWED_TG_ID and str(message.from_user.id) != ALLOWED_TG_ID:
        await message.answer("Доступ разрешён только владельцу ассистента.")
        return

    _save_owner_chat_id(message.chat.id)
    await message.answer(
        f"Привет! Я персональный ИИ-ассистент «{AGENT_NAME}».\n"
        f"Твой chat_id ({message.chat.id}) сохранён — сюда будут приходить напоминания."
    )


@dp.message()
async def handle_message(message: types.Message) -> None:
    if not message.text or not message.from_user:
        return

    if ALLOWED_TG_ID and str(message.from_user.id) != ALLOWED_TG_ID:
        await message.answer("Доступ разрешён только владельцу ассистента.")
        return

    _save_owner_chat_id(message.chat.id)
    await message.bot.send_chat_action(chat_id=message.chat.id, action="typing")
    reply = await submit_task(message.text, user_id="owner")

    for i in range(0, len(reply), 4000):
        await message.answer(reply[i : i + 4000])


async def main(handle_signals: bool = True) -> None:
    if not BOT_TOKEN:
        raise RuntimeError("Не задан TELEGRAM_BOT_TOKEN в файле .env")

    session = AiohttpSession(proxy=TELEGRAM_PROXY) if TELEGRAM_PROXY else None
    bot = Bot(token=BOT_TOKEN, session=session) if session else Bot(token=BOT_TOKEN)
    print(f"=== Telegram-бот «{AGENT_NAME}» запущен ===")
    await dp.start_polling(bot, handle_signals=handle_signals)


if __name__ == "__main__":
    asyncio.run(main())