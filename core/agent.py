from datetime import datetime
import json
import os
import subprocess
from pathlib import Path
from typing import Any

import httpx
from dotenv import load_dotenv

load_dotenv()

from core.compaction import compact_if_needed
from core.mcp_client import MCPManager
from memory.store import (
    get_history,
    init_db,
    recall_facts,
    remember_fact,
    replace_history_with_summary,
    save_message,
)

ROOT_DIR = Path(__file__).resolve().parent.parent
WORKSPACE_DIR = ROOT_DIR / "workspace"
SKILLS_DIR = ROOT_DIR / "skills"

AGENT_NAME = os.getenv("AGENT_NAME", "ОГРЫЗОК")
GATEWAY_URL = os.getenv("LITELLM_BASE_URL", "http://127.0.0.1:4000").rstrip("/") + "/v1/chat/completions"
API_KEY = os.getenv("LITELLM_API_KEY", "sk-local")
MODEL_NAME = os.getenv("LITELLM_MODEL", "default-llm")


def _safe_workspace_path(rel_path: str) -> Path:
    WORKSPACE_DIR.mkdir(parents=True, exist_ok=True)
    cleaned = (rel_path or ".").lstrip("/\\")
    target = (WORKSPACE_DIR / cleaned).resolve()
    ws_resolved = WORKSPACE_DIR.resolve()
    if target != ws_resolved and ws_resolved not in target.parents:
        raise ValueError(f"Путь '{rel_path}' выходит за пределы workspace.")
    return target


def list_directory(path: str = ".") -> str:
    target = _safe_workspace_path(path)
    if not target.exists():
        return f"Директория '{path}' не существует."
    entries = sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
    if not entries:
        return "(пусто)"
    return "\n".join(f"{'[DIR] ' if e.is_dir() else '[FILE] '}{e.name}" for e in entries)


def read_file(path: str, max_chars: int = 8000) -> str:
    target = _safe_workspace_path(path)
    if not target.is_file():
        return f"Файл '{path}' не найден."
    content = target.read_text(encoding="utf-8", errors="replace")
    return content[:max_chars] if len(content) > max_chars else content


def write_file(path: str, content: str) -> str:
    target = _safe_workspace_path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return f"Файл '{path}' записан ({len(content)} символов)."


def edit_file(path: str, old_text: str, new_text: str) -> str:
    target = _safe_workspace_path(path)
    if not target.is_file():
        return f"Файл '{path}' не найден."
    current = target.read_text(encoding="utf-8", errors="replace")
    if old_text not in current:
        return f"Фрагмент не найден в '{path}'."
    updated = current.replace(old_text, new_text, 1)
    target.write_text(updated, encoding="utf-8")
    return f"Файл '{path}' обновлён."


def run_shell(command: str, timeout: int = 30) -> str:
    proc = subprocess.run(
        command,
        shell=True,
        cwd=str(ROOT_DIR),
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    out = (proc.stdout or "").strip()
    err = (proc.stderr or "").strip()
    combined = "\n".join(x for x in (out, err) if x).strip()
    if len(combined) > 6000:
        combined = combined[:6000] + "\n...(вывод усечён)"
    return f"exit_code={proc.returncode}\n{combined or '(пустой вывод)'}"


def collect_agents_md() -> str:
    parts: list[str] = []
    for candidate in (ROOT_DIR / "AGENTS.md", WORKSPACE_DIR / "AGENTS.md"):
        if candidate.is_file():
            parts.append(f"### {candidate.relative_to(ROOT_DIR)}\n{candidate.read_text(encoding='utf-8').strip()}")
    return "\n\n".join(parts)


def get_skills_index() -> str:
    if not SKILLS_DIR.is_dir():
        return "(навыки не найдены)"
    lines: list[str] = []
    for skill_md in sorted(SKILLS_DIR.glob("*/SKILL.md")):
        skill_name = skill_md.parent.name
        text = skill_md.read_text(encoding="utf-8", errors="replace")
        desc = ""
        for line in text.splitlines():
            if line.lower().startswith("description:"):
                desc = line.split(":", 1)[1].strip()
                break
        if not desc:
            for line in text.splitlines():
                s = line.strip()
                if s and not s.startswith("#") and not s.startswith("---"):
                    desc = s[:120]
                    break
        lines.append(f"- {skill_name}: {desc}")
    return "\n".join(lines) if lines else "(навыки не найдены)"


def load_skill(skill_name: str) -> str:
    skill_md = (SKILLS_DIR / skill_name / "SKILL.md").resolve()
    if not skill_md.is_file() or SKILLS_DIR.resolve() not in skill_md.parents:
        return f"Навык '{skill_name}' не найден."
    return skill_md.read_text(encoding="utf-8", errors="replace")


def read_skill_resource(skill_name: str, resource_path: str) -> str:
    base = (SKILLS_DIR / skill_name).resolve()
    target = (base / resource_path.lstrip("/\\")).resolve()
    if base not in target.parents or not target.is_file():
        return f"Ресурс '{resource_path}' в навыке '{skill_name}' не найден."
    return target.read_text(encoding="utf-8", errors="replace")


def _run_skill_script(rel_script: str, args: list[str]) -> str:
    proc = subprocess.run(
        ["python3", str(ROOT_DIR / rel_script), *args],
        cwd=str(ROOT_DIR),
        capture_output=True,
        text=True,
        timeout=30,
    )
    out = (proc.stdout or "").strip()
    err = (proc.stderr or "").strip()
    if proc.returncode != 0:
        return f"Ошибка {rel_script} (code={proc.returncode}): {err or out}"
    return out or "(готово)"


def skill_web_search(query: str) -> str:
    return _run_skill_script("skills/web_search/tool.py", ["search", query])


def skill_add_reminder(text: str, in_minutes: int = 10, at: str | None = None) -> str:
    args = ["add", text]
    if at:
        args.extend(["--at", at])
    else:
        args.extend(["--in-minutes", str(in_minutes)])
    return _run_skill_script("skills/reminders/tool.py", args)


def skill_list_reminders() -> str:
    return _run_skill_script("skills/reminders/tool.py", ["list"])


def skill_calendar_add(calendar: str, title: str, start: str, end: str) -> str:
    return _run_skill_script("skills/calendars/tool.py", ["add", calendar, title, start, end])


def skill_calendar_conflicts() -> str:
    return _run_skill_script("skills/calendars/tool.py", ["conflicts"])


def skill_save_java_note(topic: str, body: str) -> str:
    return _run_skill_script("skills/java_study/tool.py", ["save", topic, body])


TOOLS_SCHEMA: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "list_directory",
            "description": "Показать файлы и папки внутри workspace.",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string", "default": "."}},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Прочитать текстовый файл из workspace.",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "Создать или перезаписать файл внутри workspace.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "content": {"type": "string"},
                },
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "edit_file",
            "description": "Заменить фрагмент текста в файле внутри workspace.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "old_text": {"type": "string"},
                    "new_text": {"type": "string"},
                },
                "required": ["path", "old_text", "new_text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_shell",
            "description": "Выполнить shell-команду в корне проекта.",
            "parameters": {
                "type": "object",
                "properties": {"command": {"type": "string"}},
                "required": ["command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "load_skill",
            "description": "Загрузить полные инструкции навыка (SKILL.md) по имени.",
            "parameters": {
                "type": "object",
                "properties": {"skill_name": {"type": "string"}},
                "required": ["skill_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_skill_resource",
            "description": "Прочитать дополнительный файл внутри каталога навыка.",
            "parameters": {
                "type": "object",
                "properties": {
                    "skill_name": {"type": "string"},
                    "resource_path": {"type": "string"},
                },
                "required": ["skill_name", "resource_path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "remember_fact",
            "description": "Сохранить важный факт о пользователе или проекте в долговременную память.",
            "parameters": {
                "type": "object",
                "properties": {"fact_text": {"type": "string"}},
                "required": ["fact_text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "recall_facts",
            "description": "Найти релевантные факты в долговременной памяти по запросу.",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string"}},
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "skill_web_search",
            "description": "Найти информацию в интернете по запросу через навык web_search.",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string"}},
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "skill_add_reminder",
            "description": "Добавить напоминание (через in_minutes или в точное время at в ISO-формате).",
            "parameters": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "in_minutes": {"type": "integer", "default": 10},
                    "at": {"type": "string"},
                },
                "required": ["text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "skill_list_reminders",
            "description": "Показать список активных напоминаний.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "skill_calendar_add",
            "description": "Добавить событие в календарь 'work' или 'study'.",
            "parameters": {
                "type": "object",
                "properties": {
                    "calendar": {"type": "string", "enum": ["work", "study"]},
                    "title": {"type": "string"},
                    "start": {"type": "string"},
                    "end": {"type": "string"},
                },
                "required": ["calendar", "title", "start", "end"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "skill_calendar_conflicts",
            "description": "Проверить пересечения событий между календарями work и study.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "skill_save_java_note",
            "description": "Сохранить разбор или конспект по Java/Spring в workspace/notes.",
            "parameters": {
                "type": "object",
                "properties": {
                    "topic": {"type": "string"},
                    "body": {"type": "string"},
                },
                "required": ["topic", "body"],
            },
        },
    },
]


def build_system_prompt(user_id: str, user_prompt: str) -> str:
    root_agents = collect_agents_md()
    skills_list = get_skills_index()
    relevant_facts = recall_facts(user_id, user_prompt, top_k=3)
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S (%A)")
    return (
        f"Ты персональный ИИ-ассистент «{AGENT_NAME}».\n"
        f"Текущая дата и время: {now_str}. Всегда опирайся на эту дату при расчёте 'сегодня', 'завтра' и ISO-времени для напоминаний и календарей.\n"
        "Ты работаешь одновременно в двух интерфейсах — терминале (CLI) и Telegram-боте — "
        "используя единую историю диалога и общую память. Когда пользователь спрашивает о переписке "
        "в Telegram или в консоли, отвечай по единой истории сообщений и фактам из памяти.\n"
        "Если пользователь сообщает важные личные данные, предпочтения или задачи — сохраняй их через remember_fact.\n\n"
        f"Релевантные факты из долговременной памяти:\n{relevant_facts}\n\n"
        f"Доступные навыки (вызывай load_skill перед использованием):\n{skills_list}\n\n"
        f"Все напоминания создаются только через навык напоминаний (в SQLite) и автоматически отправляются в Telegram фоновым воркером — не пытайся редактировать файлы напоминаний вручную."
        f"{root_agents}"
    ).strip()


def run_agent(user_prompt: str, user_id: str = "owner") -> str:
    init_db()
    user_msg = {"role": "user", "content": user_prompt}
    save_message(user_id, user_msg)

    mcp = MCPManager()
    all_tools = TOOLS_SCHEMA + mcp.get_openai_tools()

    messages = [{"role": "system", "content": build_system_prompt(user_id, user_prompt)}] + get_history(user_id)
    headers = {"Authorization": f"Bearer {API_KEY}", "Content-Type": "application/json"}

    tool_registry: dict[str, Any] = {
        "list_directory": list_directory,
        "read_file": read_file,
        "write_file": write_file,
        "edit_file": edit_file,
        "run_shell": run_shell,
        "load_skill": load_skill,
        "read_skill_resource": read_skill_resource,
        "remember_fact": lambda fact_text: remember_fact(user_id, fact_text),
        "recall_facts": lambda query: recall_facts(user_id, query),
        "skill_web_search": skill_web_search,
        "skill_add_reminder": skill_add_reminder,
        "skill_list_reminders": skill_list_reminders,
        "skill_calendar_add": skill_calendar_add,
        "skill_calendar_conflicts": skill_calendar_conflicts,
        "skill_save_java_note": skill_save_java_note,
    }

    try:
        with httpx.Client(timeout=60.0) as client:
            for _ in range(12):
                messages, summary, recent = compact_if_needed(messages)
                if summary is not None:
                    replace_history_with_summary(user_id, summary, recent)

                payload = {"model": MODEL_NAME, "messages": messages, "tools": all_tools}
                response = client.post(GATEWAY_URL, headers=headers, json=payload)
                response.raise_for_status()

                assistant_msg = response.json()["choices"][0]["message"]
                messages.append(assistant_msg)
                save_message(user_id, assistant_msg)

                tool_calls = assistant_msg.get("tool_calls")
                if not tool_calls:
                    return assistant_msg.get("content", "")

                for call in tool_calls:
                    fn_name = call["function"]["name"]
                    raw_args = call["function"].get("arguments") or "{}"
                    try:
                        fn_args = json.loads(raw_args)
                        print(f"[TOOL] {fn_name}({fn_args})")
                        if mcp.is_mcp_tool(fn_name):
                            result = mcp.call_tool(fn_name, fn_args)
                        elif fn_name in tool_registry:
                            result = tool_registry[fn_name](**fn_args)
                        else:
                            result = f"Ошибка: неизвестный инструмент '{fn_name}'."
                    except Exception as exc:
                        result = (
                            f"Ошибка вызова {fn_name}: {type(exc).__name__}: {exc}. "
                            "Проверь точные имена параметров по схеме инструмента и повтори вызов."
                        )
                        print(f"[TOOL ERROR] {result}")

                    tool_msg = {
                        "role": "tool",
                        "tool_call_id": call["id"],
                        "content": str(result),
                    }
                    messages.append(tool_msg)
                    save_message(user_id, tool_msg)

        return "Превышен лимит шагов агента."
    finally:
        mcp.close_all()


if __name__ == "__main__":
    print(f"=== Ассистент «{AGENT_NAME}» запущен ===")
    while True:
        try:
            q = input("\nВы: ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not q or q.lower() in {"exit", "quit", "выход"}:
            break
        print(f"\n{AGENT_NAME}: {run_agent(q, user_id='owner')}")