import os
from pathlib import Path

from dotenv import load_dotenv

BOT_DIR = Path(__file__).resolve().parent
ROOT = BOT_DIR.parent
load_dotenv(ROOT / ".env")

TOKEN = os.getenv("TOKEN", "")
DATABASE_URL = os.getenv("DATABASE_URL", "")
engine_url = DATABASE_URL
backend_api_url = "http://127.0.0.1:8765"
yatoken = os.getenv("YADISK_TOKEN", "")
DATA_DIR = Path(os.getenv("ELIZAR_DATA_DIR") or (BOT_DIR / "data")).resolve()
IMPORT_TOKEN = os.getenv("ELIZAR_IMPORT_TOKEN", "")
IMPORT_OWNER = int(os.getenv("ELIZAR_IMPORT_OWNER") or "0")
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
TOKENHARBOR_API_KEY = os.getenv("TOKENHARBOR_API_KEY", "")
GROQ_MAX_MINUTES = float(os.getenv("GROQ_MAX_MINUTES") or "30")
device = os.getenv("WHISPER_DEVICE", "cpu")
WHISPER_MODEL = os.getenv("WHISPER_MODEL", "large-v3")
PATH_TO_CONFIG = BOT_DIR / "config.yaml"
