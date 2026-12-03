import json
import os
import sys
from pathlib import Path
import httpx
from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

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

load_dotenv()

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
]

TOOL_REGISTRY = {
    "list_directory": list_directory,
    "read_file": read_file,
    "write_file": write_file,
    "edit_file": edit_file,
    "load_skill": load_skill,
    "read_skill_resource": read_skill_resource,
    "run_shell": run_shell,
}


def build_system_prompt() -> str:
    root_agents = collect_agents_md(".")
    skills_list = get_skills_index()
    return (
        "Ты персональный ИИ-ассистент «Огрызок».\n"
        "Перед выполнением задач проверяй доступные навыки и соблюдай правила AGENTS.md.\n\n"
        f"Доступные навыки (вызывай load_skill перед использованием):\n{skills_list}\n\n"
        f"{root_agents}"
    ).strip()


def run_agent(user_prompt: str) -> str:
    messages = [
        {"role": "system", "content": build_system_prompt()},
        {"role": "user", "content": user_prompt},
    ]
    headers = {"Authorization": f"Bearer {API_KEY}", "Content-Type": "application/json"}

    with httpx.Client(timeout=60.0) as client:
        for _ in range(12):
            payload = {"model": "default-llm", "messages": messages, "tools": TOOLS_SCHEMA}
            response = client.post(GATEWAY_URL, headers=headers, json=payload)
            response.raise_for_status()

            assistant_msg = response.json()["choices"][0]["message"]
            messages.append(assistant_msg)

            tool_calls = assistant_msg.get("tool_calls")
            if not tool_calls:
                return assistant_msg.get("content", "")

            for call in tool_calls:
                fn_name = call["function"]["name"]
                raw_args = call["function"].get("arguments") or "{}"
                try:
                    fn_args = json.loads(raw_args)
                    print(f"[TOOL] {fn_name}({fn_args})")
                    if fn_name not in TOOL_REGISTRY:
                        result = f"Ошибка: неизвестный инструмент '{fn_name}'."
                    else:
                        result = TOOL_REGISTRY[fn_name](**fn_args)
                except Exception as exc:
                    result = (
                        f"Ошибка вызова {fn_name}: {type(exc).__name__}: {exc}. "
                        "Проверь точные имена параметров по схеме инструмента и повтори вызов."
                    )
                    print(f"[TOOL ERROR] {result}")

                messages.append({
                    "role": "tool",
                    "tool_call_id": call["id"],
                    "content": str(result),
                })

    return "Превышен лимит шагов агента."


if __name__ == "__main__":
    print("=== Ассистент «ОГРЫЗОК» запущен ===")
    prompt = (
        "Выполни навык env-check, а затем создай в workspace файл app/calc.py "
        "с функцией сложения двух чисел по правилам проекта и запусти его через bash."
    )
    print("\nОтвет:\n", run_agent(prompt))