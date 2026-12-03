import os
import subprocess
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
WORKSPACE_DIR = (BASE_DIR / "workspace").resolve()
SKILLS_DIR = (BASE_DIR / "skills").resolve()
SANDBOX_CONTAINER = os.getenv("SANDBOX_CONTAINER", "ogryzok-sandbox")


def _safe_path(rel_path: str) -> Path:
    target = (WORKSPACE_DIR / rel_path).resolve()
    if not target.is_relative_to(WORKSPACE_DIR):
        raise ValueError("Доступ запрещён: выход за пределы workspace.")
    return target


def collect_agents_md(rel_path: str = ".") -> str:
    """Собирает AGENTS.md от корня workspace до целевой папки (ближайший имеет высший приоритет)."""
    target = _safe_path(rel_path)
    current = target if target.is_dir() else target.parent
    chain: list[str] = []

    while True:
        for filename in ("AGENTS.md", "AGENT.md"):
            agents_file = current / filename
            if agents_file.is_file():
                rel = agents_file.relative_to(WORKSPACE_DIR)
                chain.append(f"### Источник: {rel}\n{agents_file.read_text(encoding='utf-8')}")
                break
        if current == WORKSPACE_DIR:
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
        text = skill_md.read_text(encoding="utf-8")
        name, desc = skill_md.parent.name, ""
        if text.startswith("---"):
            parts = text.split("---", 2)
            if len(parts) >= 3:
                for line in parts[1].splitlines():
                    if line.startswith("name:"):
                        name = line.split(":", 1)[1].strip().strip('"\'')
                    elif line.startswith("description:"):
                        desc = line.split(":", 1)[1].strip().strip('"\'')
        items.append(f"- {name}: {desc}")
    return "\n".join(items) if items else "Навыки не найдены."


def list_directory(path: str = ".", max_depth: int = 3) -> str:
    """Иерархическое чтение структуры каталога."""
    root = _safe_path(path)
    if not root.exists():
        return f"Путь не найден: {path}"
    lines: list[str] = []

    def walk(current: Path, depth: int) -> None:
        if depth > max_depth:
            return
        for entry in sorted(current.iterdir(), key=lambda p: (not p.is_dir(), p.name)):
            if entry.name in {".git", "__pycache__", ".venv", "node_modules"}:
                continue
            indent = "  " * depth
            suffix = "/" if entry.is_dir() else ""
            lines.append(f"{indent}{entry.name}{suffix}")
            if entry.is_dir():
                walk(entry, depth + 1)

    walk(root, 0)
    tree = "\n".join(lines) or "(пустая папка)"
    agents_ctx = collect_agents_md(path)
    return f"{tree}\n\n{agents_ctx}".strip()


def read_file(path: str) -> str:
    target = _safe_path(path)
    if not target.is_file():
        return f"Файл не найден: {path}"
    content = target.read_text(encoding="utf-8")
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
    skill_md = skill_dir / "SKILL.md"
    if not skill_dir.is_relative_to(SKILLS_DIR) or not skill_md.is_file():
        return f"Навык '{skill_name}' не найден."

    content = skill_md.read_text(encoding="utf-8")
    bundled: list[str] = []
    for folder in ("scripts", "references", "assets"):
        sub = skill_dir / folder
        if sub.is_dir():
            for f in sorted(sub.rglob("*")):
                if f.is_file():
                    bundled.append(str(f.relative_to(skill_dir)))

    if bundled:
        files_list = "\n".join(f"- {p}" for p in bundled)
        content += f"\n\n---\nДоступные ресурсы навыка (читай через read_skill_resource или запускай из /skills/{skill_name}):\n{files_list}"
    return content


def read_skill_resource(skill_name: str, resource_path: str) -> str:
    """Стадия Execution: чтение вложенных файлов скилла."""
    skill_dir = (SKILLS_DIR / skill_name).resolve()
    target = (skill_dir / resource_path).resolve()
    if not target.is_relative_to(skill_dir) or not target.is_file():
        return f"Ресурс '{resource_path}' не найден в навыке '{skill_name}'."
    return target.read_text(encoding="utf-8")


def run_shell(command: str, shell: str = "bash") -> str:
    """Выполняет команду в изолированной Docker-песочнице (bash или pwsh)."""
    if shell == "pwsh":
        cmd = ["docker", "exec", "-w", "/workspace", SANDBOX_CONTAINER, "pwsh", "-NoProfile", "-Command", command]
    else:
        cmd = ["docker", "exec", "-w", "/workspace", SANDBOX_CONTAINER, "bash", "-c", command]

    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        return f"exit_code: {res.returncode}\nstdout:\n{res.stdout.strip()}\nstderr:\n{res.stderr.strip()}".strip()
    except subprocess.TimeoutExpired:
        return "Ошибка: превышен таймаут выполнения команды (30 сек)."