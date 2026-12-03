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
BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
ALLOWED_TG_ID = os.getenv("ALLOWED_TG_ID", "").strip()
TELEGRAM_PROXY = os.getenv("TELEGRAM_PROXY", "").strip()

dp = Dispatcher()


@dp.message(CommandStart())
async def cmd_start(message: types.Message) -> None:
    await message.answer(
        f"Привет! Я персональный ИИ-ассистент «{AGENT_NAME}».\n"
        "Пиши любую задачу — у нас общая память и рабочее пространство с CLI."
    )


@dp.message()
async def handle_message(message: types.Message) -> None:
    if not message.text or not message.from_user:
        return

    if ALLOWED_TG_ID and str(message.from_user.id) != ALLOWED_TG_ID:
        await message.answer("Доступ разрешён только владельцу ассистента.")
        return

    await message.bot.send_chat_action(chat_id=message.chat.id, action="typing")
    reply = await submit_task(message.text, user_id="owner")

    for i in range(0, len(reply), 4000):
        await message.answer(reply[i : i + 4000])


async def main() -> None:
    if not BOT_TOKEN:
        raise RuntimeError("Не задан TELEGRAM_BOT_TOKEN в файле .env")

    session = AiohttpSession(proxy=TELEGRAM_PROXY) if TELEGRAM_PROXY else None
    bot = Bot(token=BOT_TOKEN, session=session) if session else Bot(token=BOT_TOKEN)
    print(f"=== Telegram-бот «{AGENT_NAME}» запущен ===")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())