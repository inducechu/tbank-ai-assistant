import asyncio
import threading
from collections import defaultdict
from core.agent import run_agent

_user_locks: dict[str, threading.Lock] = defaultdict(threading.Lock)


def submit_task_sync(prompt: str, user_id: str = "owner") -> str:
    """Синхронная постановка задачи в очередь (для CLI и фоновых воркеров)."""
    with _user_locks[user_id]:
        return run_agent(prompt, user_id=user_id)


async def submit_task(prompt: str, user_id: str = "owner") -> str:
    """Асинхронная постановка задачи в очередь без блокировки event loop (для Telegram)."""
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, submit_task_sync, prompt, user_id)