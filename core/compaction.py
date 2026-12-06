import json
import os
import httpx
from dotenv import load_dotenv

load_dotenv()

GATEWAY_URL = "http://localhost:4000/v1/chat/completions"
API_KEY = os.getenv("LITELLM_MASTER_KEY", "sk-ogryzok-local-123")
MAX_CONTEXT_TOKENS = int(os.getenv("MAX_CONTEXT_TOKENS", "6000"))


def estimate_tokens(messages: list[dict]) -> int:
    """Оценивает размер контекста в токенах (~2 символа кириллицы/JSON на токен)."""
    raw = json.dumps(messages, ensure_ascii=False)
    return len(raw) // 2


def compact_if_needed(messages: list[dict], keep_last: int = 4) -> tuple[list[dict], str | None, list[dict]]:
    """При превышении лимита окна суммаризирует старые сообщения через LLM."""
    current_tokens = estimate_tokens(messages)
    if current_tokens <= MAX_CONTEXT_TOKENS or len(messages) <= keep_last + 2:
        return messages, None, []

    system_msg = messages[0]
    history = messages[1:]

    # Не разрываем пару assistant(tool_calls) -> tool на границе среза
    split_idx = max(1, len(history) - keep_last)
    while split_idx < len(history) and history[split_idx].get("role") == "tool":
        split_idx += 1

    old_part = history[:split_idx]
    recent_part = history[split_idx:]
    if not old_part:
        return messages, None, []

    print(f"[COMPACTION] Контекст ({current_tokens} токенов) превысил порог {MAX_CONTEXT_TOKENS}. Сжимаю...")

    summary_prompt = [
        {
            "role": "system",
            "content": (
                "Ты модуль сжатия контекста ассистента «ОГРЫЗОК». Кратко резюмируй историю: "
                "цель пользователя, выполненные действия, изменённые файлы и ключевые факты."
            ),
        },
        {"role": "user", "content": json.dumps(old_part, ensure_ascii=False)},
    ]

    headers = {"Authorization": f"Bearer {API_KEY}", "Content-Type": "application/json"}
    with httpx.Client(timeout=45.0) as client:
        resp = client.post(
            GATEWAY_URL,
            headers=headers,
            json={"model": "default-llm", "messages": summary_prompt},
        )
        resp.raise_for_status()
        summary_text = resp.json()["choices"][0]["message"]["content"]

    compacted = [
        system_msg,
        {"role": "system", "content": f"Сводка предыдущего диалога:\n{summary_text}"},
        *recent_part,
    ]
    return compacted, summary_text, recent_part