import html
import re
import sys
import urllib.parse
import urllib.request


def search_web(query: str, max_results: int = 5) -> str:
    url = "https://html.duckduckgo.com/html/?q=" + urllib.parse.quote_plus(query)
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"},
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        raw_html = resp.read().decode("utf-8", errors="ignore")

    titles = re.findall(r'class="result__a"[^>]*>(.*?)</a>', raw_html)
    links = re.findall(r'class="result__url"[^>]*>(.*?)</a>', raw_html)
    snippets = re.findall(r'class="result__snippet"[^>]*>(.*?)</a>|class="result__snippet"[^>]*>(.*?)</div>', raw_html)

    items: list[str] = []
    for i in range(min(max_results, len(titles))):
        t = html.unescape(re.sub(r"<.*?>", "", titles[i])).strip()
        u = html.unescape(re.sub(r"<.*?>", "", links[i])).strip() if i < len(links) else ""
        sn_raw = ""
        if i < len(snippets):
            sn_raw = snippets[i][0] or snippets[i][1] or ""
        sn = html.unescape(re.sub(r"<.*?>", "", sn_raw)).strip()
        items.append(f"{i + 1}. {t}\n   URL: {u}\n   {sn}")

    return "\n\n".join(items) if items else "Результатов не найдено."


def fetch_url(url: str, max_chars: int = 2500) -> str:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"},
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        raw_html = resp.read().decode("utf-8", errors="ignore")
    cleaned = re.sub(r"<(script|style).*?>.*?</\1>", " ", raw_html, flags=re.S | re.I)
    text = re.sub(r"<.*?>", " ", cleaned)
    text = html.unescape(re.sub(r"\s+", " ", text)).strip()
    return text[:max_chars] if text else "Не удалось извлечь текст."


if __name__ == "__main__":
    if len(sys.argv) < 3:
        print("Использование: python3 tool.py [search|fetch] <query_or_url>")
        sys.exit(1)
    mode, arg = sys.argv[1], sys.argv[2]
    if mode == "search":
        print(search_web(arg))
    elif mode == "fetch":
        print(fetch_url(arg))
    else:
        print(f"Неизвестный режим: {mode}")