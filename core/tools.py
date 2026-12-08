import re
from pathlib import Path

import httpx
import yaml

from core.config import SANDBOX_URL, SKILLS_DIR, WORKSPACE_DIR


def _safe_path(rel_path: str) -> Path:
    root = WORKSPACE_DIR.resolve()
    target = (root / rel_path).resolve()
    if not target.is_relative_to(root):
        raise ValueError("Доступ запрещён: выход за пределы workspace.")
    return target


def collect_agents_md(rel_path: str = ".") -> str:
    """Собирает AGENTS.md от корня workspace до целевой папки (ближайший имеет высший приоритет)."""
    target = _safe_path(rel_path)
    root = WORKSPACE_DIR.resolve()
    current = target if target == root or target.is_dir() else target.parent
    chain: list[str] = []

    while True:
        for filename in ("AGENTS.md", "AGENT.md"):
            agents_file = current / filename
            if agents_file.is_file() and agents_file.resolve().is_relative_to(root):
                rel = agents_file.relative_to(root)
                with agents_file.open(encoding="utf-8", errors="replace") as file:
                    chain.append(f"### Источник: {rel}\n{file.read(6000)}")
                break
        if current == root:
            break
        current = current.parent

    if not chain:
        return ""
    header = "Правила проекта (при конфликте приоритет у файла глубже в дереве каталогов):"
    return f"{header}\n\n" + "\n\n".join(reversed(chain))


def get_skills_index() -> str:
    """Стадия Discovery: читает только name и description из YAML-шапки всех SKILL.md."""
    if not SKILLS_DIR.exists():
        return "Навыки не найдены."
    items: list[str] = []
    for skill_md in sorted(SKILLS_DIR.glob("*/SKILL.md")):
        if not skill_md.resolve().is_relative_to(SKILLS_DIR.resolve()):
            continue
        with skill_md.open(encoding="utf-8") as file:
            if file.readline().strip() != "---":
                continue
            metadata = []
            for line in file:
                if line.strip() == "---":
                    break
                metadata.append(line)
                if len(metadata) > 250:
                    break
            else:
                continue
        if len(metadata) > 250:
            continue
        try:
            fields = yaml.safe_load("".join(metadata))
        except yaml.YAMLError:
            continue
        if not isinstance(fields, dict):
            continue
        name, description = fields.get("name"), fields.get("description")
        if (
            name == skill_md.parent.name
            and len(name) <= 64
            and re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name)
            and isinstance(description, str)
            and 0 < len(description.strip()) <= 1024
        ):
            items.append(f"- {name}: {description.strip()}")
    return "\n".join(items) if items else "Навыки не найдены."


def list_directory(path: str = ".", max_depth: int = 3) -> str:
    """Иерархическое чтение структуры каталога."""
    root = _safe_path(path)
    if not root.is_dir():
        return f"Каталог не найден: {path}"
    if not 1 <= max_depth <= 8:
        raise ValueError("Глубина должна быть от 1 до 8.")
    lines: list[str] = []

    def walk(current: Path, depth: int) -> None:
        if depth >= max_depth or len(lines) >= 200:
            return
        for entry in sorted(current.iterdir(), key=lambda p: (not p.is_dir(), p.name)):
            if len(lines) >= 200:
                break
            if entry.is_symlink() or entry.name in {".git", "__pycache__", ".venv", "node_modules"}:
                continue
            indent = "  " * depth
            suffix = "/" if entry.is_dir() else ""
            lines.append(f"{indent}{entry.name}{suffix}")
            if entry.is_dir():
                walk(entry, depth + 1)

    walk(root, 0)
    tree = "\n".join(lines) or "(пустая папка)"
    if len(lines) >= 200:
        tree += "\n… показаны первые 200 записей"
    agents_ctx = collect_agents_md(path)
    return f"{tree}\n\n{agents_ctx}".strip()


def read_file(path: str) -> str:
    target = _safe_path(path)
    if not target.is_file():
        return f"Файл не найден: {path}"
    with target.open(encoding="utf-8", errors="replace") as file:
        content = file.read(8001)
    if len(content) > 8000:
        content = content[:8000] + "\n… вывод усечён"
    agents_ctx = collect_agents_md(path)
    return f"{content}\n\n{agents_ctx}".strip()


def write_file(path: str, content: str) -> str:
    target = _safe_path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return f"Файл {path} записан ({len(content)} символов)."


def edit_file(path: str, old_text: str, new_text: str) -> str:
    target = _safe_path(path)
    if not target.is_file():
        return f"Файл не найден: {path}"
    data = target.read_text(encoding="utf-8")
    if old_text not in data:
        return "Ошибка: фрагмент old_text не найден в файле."
    target.write_text(data.replace(old_text, new_text, 1), encoding="utf-8")
    return f"Файл {path} обновлён."


def load_skill(skill_name: str) -> str:
    """Стадия Activation: загружает SKILL.md и список ресурсов (scripts, references, assets)."""
    skill_dir = (SKILLS_DIR / skill_name).resolve()
    skill_md = (skill_dir / "SKILL.md").resolve()
    if skill_dir.parent != SKILLS_DIR.resolve() or not skill_md.is_relative_to(skill_dir) or not skill_md.is_file():
        return f"Навык '{skill_name}' не найден."

    content = skill_md.read_text(encoding="utf-8")
    bundled: list[str] = []
    for folder in ("scripts", "references", "assets"):
        sub = skill_dir / folder
        if sub.is_dir():
            for f in sorted(sub.rglob("*")):
                if f.is_file() and f.resolve().is_relative_to(skill_dir):
                    bundled.append(str(f.relative_to(skill_dir)))

    if bundled:
        files_list = "\n".join(f"- {p}" for p in bundled)
        content += f"\n\n---\nДоступные ресурсы навыка (читай через read_skill_resource или запускай из /skills/{skill_name}):\n{files_list}"
    return content


def read_skill_resource(skill_name: str, resource_path: str) -> str:
    """Стадия Execution: чтение вложенных файлов скилла."""
    skill_dir = (SKILLS_DIR / skill_name).resolve()
    target = (skill_dir / resource_path).resolve()
    if (
        skill_dir.parent != SKILLS_DIR.resolve()
        or not target.is_relative_to(skill_dir)
        or not target.is_file()
    ):
        return f"Ресурс '{resource_path}' не найден в навыке '{skill_name}'."
    with target.open(encoding="utf-8", errors="replace") as file:
        return file.read(8000)


def run_shell(command: str, shell: str = "bash") -> str:
    """Выполняет команду в изолированной Docker-песочнице (bash или pwsh)."""
    if shell not in {"bash", "pwsh"}:
        raise ValueError("Допустимые оболочки: bash и pwsh.")
    if not SANDBOX_URL:
        return "Песочница недоступна. Запустите сервис sandbox и задайте SANDBOX_URL."
    try:
        with httpx.Client(timeout=35, trust_env=False) as client:
            response = client.post(f"{SANDBOX_URL}/run", json={"shell": shell, "command": command})
            response.raise_for_status()
            return response.json()["output"]
    except httpx.HTTPError:
        return "Ошибка: связь с песочницей прервана."
