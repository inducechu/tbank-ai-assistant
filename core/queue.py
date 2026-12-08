import asyncio
import sqlite3
import threading
import time
from contextlib import closing, contextmanager

from core.agent import run_agent
from core.config import DB_PATH
from core.integrations import smart_home

LEASE_SECONDS = 60.0
INTERRUPTED_RESULT = "Выполнение прервалось. Проверьте результат последнего действия перед повтором."


@contextmanager
def _connection():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(DB_PATH, timeout=15)) as conn, conn:
        yield conn


def _enqueue(user_id: str, prompt: str) -> int:
    with _connection() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS agent_tasks (
                id INTEGER PRIMARY KEY,
                user_id TEXT NOT NULL,
                prompt TEXT,
                status TEXT NOT NULL,
                lease_until REAL,
                result TEXT
            )
            """
        )
        conn.execute("CREATE INDEX IF NOT EXISTS ix_task_queue ON agent_tasks(user_id, status, id)")
        row = conn.execute(
            "INSERT INTO agent_tasks (user_id, prompt, status) VALUES (?, ?, 'queued')", (user_id, prompt),
        )
        return int(row.lastrowid)


def _claim(user_id: str) -> tuple[int, str] | None:
    with _connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        now = time.time()
        conn.execute(
            """
            UPDATE agent_tasks SET status = 'failed', lease_until = NULL, prompt = NULL, result = ?
            WHERE user_id = ? AND status = 'running' AND lease_until < ?
            """,
            (INTERRUPTED_RESULT, user_id, now),
        )
        running = conn.execute(
            "SELECT 1 FROM agent_tasks WHERE user_id = ? AND status = 'running'", (user_id,),
        ).fetchone()
        if running:
            return None
        task = conn.execute(
            "SELECT id, prompt FROM agent_tasks WHERE user_id = ? AND status = 'queued' ORDER BY id LIMIT 1",
            (user_id,),
        ).fetchone()
        if task:
            conn.execute(
                "UPDATE agent_tasks SET status = 'running', lease_until = ? WHERE id = ?",
                (now + LEASE_SECONDS, task[0]),
            )
        return task


def _renew(task_id: int, stop: threading.Event) -> None:
    while not stop.wait(LEASE_SECONDS / 3):
        try:
            with _connection() as conn:
                conn.execute(
                    "UPDATE agent_tasks SET lease_until = ? WHERE id = ? AND status = 'running'",
                    (time.time() + LEASE_SECONDS, task_id),
                )
        except sqlite3.Error:
            # A brief lock may clear before the next renewal.
            continue


def _execute(task_id: int, prompt: str, user_id: str) -> None:
    stop = threading.Event()
    renewal = threading.Thread(target=_renew, args=(task_id, stop), daemon=True)
    renewal.start()
    try:
        try:
            result = run_agent(prompt, user_id=user_id)
            status = "done"
        except Exception as exc:
            result = f"Задача прервана ({type(exc).__name__}). Проверьте логи сервиса."
            status = "failed"
        with _connection() as conn:
            conn.execute(
                """
                UPDATE agent_tasks SET status = ?, result = ?, prompt = NULL, lease_until = NULL
                WHERE id = ? AND status = 'running'
                """,
                (status, result, task_id),
            )
    finally:
        stop.set()
        renewal.join()


def submit_task_sync(prompt: str, user_id: str = "owner") -> str:
    """Ставит задачу в общую очередь SQLite, доступную обоим процессам."""
    if prompt.split(maxsplit=1)[:1] == ["/home"]:
        parts = prompt.split()
        if len(parts) != 3 or parts[2] not in {"status", "on", "off"}:
            return "Формат: /home light.<имя> status|on|off"
        return smart_home(parts[1], parts[2])
    task_id = _enqueue(user_id, prompt)
    while True:
        with _connection() as conn:
            row = conn.execute("SELECT status, result FROM agent_tasks WHERE id = ?", (task_id,)).fetchone()
            if row and row[0] in {"done", "failed"}:
                conn.execute("DELETE FROM agent_tasks WHERE id = ?", (task_id,))
                return row[1]
        job = _claim(user_id)
        if job is None:
            time.sleep(0.2)
        else:
            _execute(*job, user_id)


async def submit_task(prompt: str, user_id: str = "owner") -> str:
    """Освобождает event loop Telegram во время обработки задачи."""
    return await asyncio.to_thread(submit_task_sync, prompt, user_id)
