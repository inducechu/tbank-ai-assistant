import json
import math
import os
import re
import sqlite3
from pathlib import Path
import httpx
from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent
DB_PATH = Path(os.getenv("DB_PATH", BASE_DIR / "data" / "ogryzok.db"))
LITELLM_BASE_URL = os.getenv("LITELLM_BASE_URL", "http://127.0.0.1:4000").rstrip("/")
GATEWAY_EMBED_URL = f"{LITELLM_BASE_URL}/v1/embeddings"
API_KEY = os.getenv("LITELLM_MASTER_KEY", "sk-ogryzok-local-123")
EMBED_MODEL = os.getenv("LITELLM_EMBED_MODEL", "default-embed")

_local_embedder = None


def _get_local_embedding(text: str) -> list[float] | None:
    """Резервная локальная векторизация, если шлюз/провайдер временно недоступен."""
    global _local_embedder
    try:
        if _local_embedder is None:
            from fastembed import TextEmbedding

            _local_embedder = TextEmbedding(model_name="intfloat/multilingual-e5-small")
        return next(_local_embedder.embed([text])).tolist()
    except Exception:
        return None


def _get_embedding(text: str) -> list[float] | None:
    """Получает вектор текста через шлюз LiteLLM (default-embed)."""
    headers = {"Authorization": f"Bearer {API_KEY}", "Content-Type": "application/json"}
    payload = {"model": EMBED_MODEL, "input": text, "encoding_format": "float"}
    try:
        with httpx.Client(timeout=20.0) as client:
            resp = client.post(GATEWAY_EMBED_URL, headers=headers, json=payload)
            resp.raise_for_status()
            return resp.json()["data"][0]["embedding"]
    except Exception as exc:
        local_vec = _get_local_embedding(text)
        if local_vec is not None:
            return local_vec
        print(f"[MEMORY WARN] Embedding недоступен, используем только FTS5: {exc}")
        return None


def _get_conn() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with _get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id TEXT NOT NULL,
                role TEXT NOT NULL,
                content TEXT,
                tool_calls_json TEXT,
                tool_call_id TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS facts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id TEXT NOT NULL,
                fact_text TEXT NOT NULL,
                embedding_json TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

            CREATE VIRTUAL TABLE IF NOT EXISTS facts_fts USING fts5(
                fact_id UNINDEXED,
                user_id UNINDEXED,
                fact_text
            );
            """
        )


def _get_embedding(text: str) -> list[float] | None:
    """Получает вектор текста через локальный шлюз LiteLLM (default-embed)."""
    headers = {"Authorization": f"Bearer {API_KEY}", "Content-Type": "application/json"}
    payload = {"model": "default-embed", "input": text, "encoding_format": "float"}
    try:
        with httpx.Client(timeout=20.0) as client:
            resp = client.post(GATEWAY_EMBED_URL, headers=headers, json=payload)
            resp.raise_for_status()
            return resp.json()["data"][0]["embedding"]
    except Exception as exc:
        print(f"[MEMORY WARN] Embedding недоступен, используем только FTS5: {exc}")
        return None


def _cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    if not vec_a or not vec_b or len(vec_a) != len(vec_b):
        return 0.0
    dot = sum(a * b for a, b in zip(vec_a, vec_b))
    norm_a = math.sqrt(sum(a * a for a in vec_a))
    norm_b = math.sqrt(sum(b * b for b in vec_b))
    return dot / (norm_a * norm_b) if norm_a and norm_b else 0.0


def save_message(user_id: str, msg: dict) -> None:
    with _get_conn() as conn:
        conn.execute(
            """
            INSERT INTO messages (user_id, role, content, tool_calls_json, tool_call_id)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                user_id,
                msg["role"],
                msg.get("content"),
                json.dumps(msg["tool_calls"], ensure_ascii=False) if msg.get("tool_calls") else None,
                msg.get("tool_call_id"),
            ),
        )


def save_messages(user_id: str, messages: list[dict]) -> None:
    if not messages:
        return
    rows = [
        (
            user_id,
            msg["role"],
            msg.get("content"),
            json.dumps(msg["tool_calls"], ensure_ascii=False) if msg.get("tool_calls") else None,
            msg.get("tool_call_id"),
        )
        for msg in messages
    ]
    with _get_conn() as conn:
        conn.executemany(
            """
            INSERT INTO messages (user_id, role, content, tool_calls_json, tool_call_id)
            VALUES (?, ?, ?, ?, ?)
            """,
            rows,
        )


def get_history(user_id: str) -> list[dict]:
    with _get_conn() as conn:
        rows = conn.execute(
            "SELECT role, content, tool_calls_json, tool_call_id FROM messages WHERE user_id = ? ORDER BY id ASC",
            (user_id,),
        ).fetchall()

    history: list[dict] = []
    for row in rows:
        item: dict = {"role": row["role"]}
        if row["content"] is not None:
            item["content"] = row["content"]
        if row["tool_calls_json"]:
            item["tool_calls"] = json.loads(row["tool_calls_json"])
        if row["tool_call_id"]:
            item["tool_call_id"] = row["tool_call_id"]
        history.append(item)
    return history


def replace_history_with_summary(user_id: str, summary_text: str, recent_messages: list[dict]) -> None:
    """Обновляет историю сообщений в БД после сжатия контекста (compaction)."""
    with _get_conn() as conn:
        conn.execute("DELETE FROM messages WHERE user_id = ?", (user_id,))
        conn.execute(
            "INSERT INTO messages (user_id, role, content) VALUES (?, ?, ?)",
            (user_id, "system", f"Сводка предыдущего диалога:\n{summary_text}"),
        )
        for msg in recent_messages:
            conn.execute(
                """
                INSERT INTO messages (user_id, role, content, tool_calls_json, tool_call_id)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    user_id,
                    msg["role"],
                    msg.get("content"),
                    json.dumps(msg["tool_calls"], ensure_ascii=False) if msg.get("tool_calls") else None,
                    msg.get("tool_call_id"),
                ),
            )


def remember_fact(user_id: str, fact_text: str) -> str:
    """Сохраняет факт в долговременную память (вектор + индекс FTS5)."""
    embedding = _get_embedding(fact_text)
    emb_json = json.dumps(embedding) if embedding else None
    with _get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO facts (user_id, fact_text, embedding_json) VALUES (?, ?, ?)",
            (user_id, fact_text, emb_json),
        )
        fact_id = cur.lastrowid
        conn.execute(
            "INSERT INTO facts_fts (fact_id, user_id, fact_text) VALUES (?, ?, ?)",
            (fact_id, user_id, fact_text),
        )
    return f"Факт сохранён в долговременную память (ID={fact_id})."


def recall_facts(user_id: str, query: str, top_k: int = 5) -> str:
    """Гибридный поиск по долговременной памяти: косинусное сходство векторов + FTS5."""
    with _get_conn() as conn:
        all_facts = conn.execute(
            "SELECT id, fact_text, embedding_json FROM facts WHERE user_id = ?",
            (user_id,),
        ).fetchall()

        if not all_facts:
            return "В долговременной памяти пока нет записей."

        fts_hits: set[int] = set()
        tokens = [w for w in re.findall(r"\w+", query) if len(w) >= 2]
        if tokens:
            safe_query = " OR ".join(tokens)
            try:
                rows = conn.execute(
                    "SELECT fact_id FROM facts_fts WHERE user_id = ? AND facts_fts MATCH ?",
                    (user_id, safe_query),
                ).fetchall()
                fts_hits = {int(r["fact_id"]) for r in rows}
            except sqlite3.OperationalError:
                pass

    query_vec = _get_embedding(query)
    scored: list[tuple[float, str]] = []
    for row in all_facts:
        vec_score = 0.0
        if query_vec and row["embedding_json"]:
            vec_score = _cosine_similarity(query_vec, json.loads(row["embedding_json"]))
        keyword_bonus = 0.35 if row["id"] in fts_hits else 0.0
        scored.append((vec_score + keyword_bonus, row["fact_text"]))

    scored.sort(key=lambda x: x[0], reverse=True)
    top_items = [f"- {text} (релевантность: {score:.2f})" for score, text in scored[:top_k] if score > 0.1]
    return "\n".join(top_items) if top_items else "Подходящих фактов в памяти не найдено."