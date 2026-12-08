import os
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parents[1]
load_dotenv(ROOT_DIR / ".env")
WORKSPACE_DIR = ROOT_DIR / "workspace"
SKILLS_DIR = ROOT_DIR / "skills"
DB_PATH = Path(os.getenv("DB_PATH", ROOT_DIR / "data" / "ogryzok.db"))
APP_TIMEZONE = ZoneInfo(os.getenv("APP_TIMEZONE", "UTC"))
SANDBOX_URL = os.getenv("SANDBOX_URL", "").strip().rstrip("/")

GATEWAY_BASE_URL = os.getenv("LITELLM_BASE_URL", "").strip().rstrip("/") or "http://127.0.0.1:4000"
GATEWAY_API_KEY = os.getenv("LITELLM_API_KEY", "").strip() or os.getenv("LITELLM_MASTER_KEY", "").strip()
GATEWAY_HEADERS = {"Authorization": f"Bearer {GATEWAY_API_KEY}"} if GATEWAY_API_KEY else {}
CHAT_MODEL = os.getenv("LITELLM_MODEL", "").strip() or "default-llm"
EMBED_MODEL = os.getenv("LITELLM_EMBED_MODEL", "").strip() or "default-embed"


def telegram_owner_id() -> int | None:
    try:
        owner_id = int(os.getenv("ALLOWED_TG_ID", ""))
    except ValueError:
        return None
    return owner_id if owner_id > 0 else None
