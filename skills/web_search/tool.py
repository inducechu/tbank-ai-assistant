import os
import re
import sys
from pathlib import Path

import httpx
from ddgs import DDGS
from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
load_dotenv(ROOT_DIR / ".env")


def _get_proxy() -> str | None:
    return (
        os.getenv("HTTPS_PROXY", "").strip()
        or os.getenv("HTTP_PROXY", "").strip()
        or os.getenv("TELEGRAM_PROXY", "").strip()
        or None
    )


def search(query: str, max_results: int = 5) -> str:
    proxy = _get_proxy()
    try:
        results = list(DDGS(proxy=proxy, timeout=15).text(query, max_results=max_results))
    except Exception as exc:
        return f"Ошибка поиска: {exc}"

    if not results:
        return "Результатов не найдено."

    lines = []
    for idx, item in enumerate(results, 1):
        title = item.get("title", "Без заголовка")
        href = item.get("href", "")
        body = item.get("body", "")
        lines.append(f"{idx}. {title}\n   URL: {href}\n   {body}")
    return "\n\n".join(lines)


def fetch(url: str, max_chars: int = 4000) -> str:
    proxy = _get_proxy()
    try:
        with httpx.Client(proxy=proxy, timeout=15.0, follow_redirects=True) as client:
            resp = client.get(url, headers={"User-Agent": "Mozilla/5.0"})
            resp.raise_for_status()
            text = re.sub(r"<[^>]+>", " ", resp.text)
            text = re.sub(r"\s+", " ", text).strip()
            return text[:max_chars] if text else "Пустая страница."
    except Exception as exc:
        return f"Ошибка загрузки страницы: {exc}"


def main() -> None:
    if len(sys.argv) < 3 or sys.argv[1] not in {"search", "fetch"}:
        print("Использование: python3 tool.py [search|fetch] <query_or_url>")
        sys.exit(1)

    cmd = sys.argv[1]
    arg = " ".join(sys.argv[2:]).strip()
    print(search(arg) if cmd == "search" else fetch(arg))


if __name__ == "__main__":
    main()
