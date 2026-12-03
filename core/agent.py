import json
import os
import sys
from pathlib import Path
import httpx
from dotenv import load_dotenv

load_dotenv()

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from core.compaction import compact_if_needed
from core.tools import (
    collect_agents_md,
    edit_file,
    get_skills_index,
    list_directory,
    load_skill,
    read_file,
    read_skill_resource,
    run_shell,
    write_file,
)
from memory.store import (
    get_history,
    init_db,
    recall_facts,
    remember_fact,
    replace_history_with_summary,
    save_message,
)

AGENT_NAME = os.getenv("AGENT_NAME", "ОГРЫЗОК")
GATEWAY_URL = "http://localhost:4000/v1/chat/completions"
API_KEY = os.getenv("LITELLM_MASTER_KEY", "sk-ogryzok-local-123")

TOOLS_SCHEMA = [
    {
        "type": "function",
        "function": {
            "name": "list_directory",
            "description": "Показывает дерево файлов и папок в workspace и подгружает правила AGENTS.md.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "default": "."},
                    "max_depth": {"type": "integer", "default": 3},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Читает файл в workspace и подгружает правила AGENTS.md для его директории.",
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
            "description": "Создаёт или перезаписывает файл в workspace.",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string"}, "content": {"type": "string"}},
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "edit_file",
            "description": "Заменяет фрагмент old_text на new_text в файле внутри workspace.",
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
            "name": "load_skill",
            "description": "Загружает полную инструкцию навыка по его имени из списка доступных скиллов.",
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
            "description": "Читает дополнительный файл (scripts/, references/, assets/) внутри навыка.",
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
            "name": "run_shell",
            "description": "Выполняет shell-команду в изолированной Docker-песочнице (bash или pwsh).",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "Текст команды для запуска."},
                    "shell": {
                        "type": "string",
                        "enum": ["bash", "pwsh"],
                        "default": "bash",
                        "description": "Оболочка: 'bash' для Linux или 'pwsh' для PowerShell 7+.",
                    },
                },
                "required": ["command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "remember_fact",
            "description": "Сохраняет важный факт, предпочтение или задачу пользователя в долговременную память.",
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
            "description": "Ищет сохранённые факты в долговременной памяти по смыслу и ключевым словам.",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string"}},
                "required": ["query"],
            },
        },
    },
]


def build_system_prompt(user_id: str, user_prompt: str) -> str:
    root_agents = collect_agents_md(".")
    skills_list = get_skills_index()
    relevant_facts = recall_facts(user_id, user_prompt, top_k=3)
    return (
        f"Ты персональный ИИ-ассистент «{AGENT_NAME}».\n"
        "Перед выполнением задач проверяй доступные навыки и соблюдай правила AGENTS.md.\n"
        "Если пользователь сообщает важные личные данные, предпочтения или дедлайны — сохраняй их через remember_fact.\n\n"
        f"Релевантные факты из долговременной памяти:\n{relevant_facts}\n\n"
        f"Доступные навыки (вызывай load_skill перед использованием):\n{skills_list}\n\n"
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

    tool_registry = {
        "list_directory": list_directory,
        "read_file": read_file,
        "write_file": write_file,
        "edit_file": edit_file,
        "load_skill": load_skill,
        "read_skill_resource": read_skill_resource,
        "run_shell": run_shell,
        "remember_fact": lambda fact_text: remember_fact(user_id, fact_text),
        "recall_facts": lambda query: recall_facts(user_id, query),
    }

    try:
        with httpx.Client(timeout=60.0) as client:
            for _ in range(12):
                messages, summary, recent = compact_if_needed(messages)
                if summary is not None:
                    replace_history_with_summary(user_id, summary, recent)

                payload = {"model": "default-llm", "messages": messages, "tools": all_tools}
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
    print(run_agent("Запомни, что я пишу бэкенд на Java и Spring, а этот проект называется ОГРЫЗОК."))
    print("\n--- Новый запрос ---")
    print(run_agent("Как тебя зовут и на чём я пишу бэкенд?"))