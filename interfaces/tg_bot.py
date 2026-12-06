import asyncio
import os
import sys
from pathlib import Path
from aiogram import Bot, Dispatcher, types
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.filters import CommandStart

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from core.config import telegram_owner_id
from core.queue import submit_task

AGENT_NAME = os.getenv("AGENT_NAME", "ОГРЫЗОК")
BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_PROXY = os.getenv("TELEGRAM_PROXY", "").strip()

dp = Dispatcher()


def configuration_error() -> str | None:
    if not BOT_TOKEN:
        return "Не задан TELEGRAM_BOT_TOKEN в файле .env."
    if telegram_owner_id() is None:
        return "Укажите числовой ALLOWED_TG_ID владельца в файле .env."
    return None


def _is_owner(message: types.Message) -> bool:
    owner_id = telegram_owner_id()
    return (
        owner_id is not None
        and message.from_user is not None
        and message.from_user.id == owner_id
        and message.chat.type == "private"
        and message.chat.id == owner_id
    )


@dp.message(CommandStart())
async def cmd_start(message: types.Message) -> None:
    if not _is_owner(message):
        await message.answer("Бот доступен владельцу в личном чате.")
        return

    await message.answer(
        f"Привет! Я персональный ИИ-ассистент «{AGENT_NAME}».\n"
        "Напоминания будут приходить в этот личный чат."
    )


@dp.message()
async def handle_message(message: types.Message) -> None:
    if not message.text or not message.from_user:
        return

    if not _is_owner(message):
        await message.answer("Бот доступен владельцу в личном чате.")
        return

    await message.bot.send_chat_action(chat_id=message.chat.id, action="typing")
    reply = await submit_task(message.text, user_id="owner")

    for i in range(0, len(reply), 4000):
        await message.answer(reply[i : i + 4000])


async def main(handle_signals: bool = True) -> None:
    error = configuration_error()
    if error:
        raise RuntimeError(error)

    session = AiohttpSession(proxy=TELEGRAM_PROXY) if TELEGRAM_PROXY else None
    bot = Bot(token=BOT_TOKEN, session=session) if session else Bot(token=BOT_TOKEN)
    print(f"=== Telegram-бот «{AGENT_NAME}» запущен ===")
    await dp.start_polling(bot, handle_signals=handle_signals)


if __name__ == "__main__":
    asyncio.run(main())