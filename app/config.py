"""Reads the settings from the .env file."""
import os
from pathlib import Path

from dotenv import load_dotenv

# The project folder is one level above this file's folder.
PROJECT_DIR = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_DIR / ".env")

# os.getenv(name, default) returns the default if the setting is missing.
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "ollama")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen3:4b-instruct")
# Asked by the browser before the app opens. Empty means no password (laptop use).
APP_PASSWORD = os.getenv("APP_PASSWORD", "").strip()  # ignore stray spaces or new lines
# Reading images needs a lot of memory, so small servers switch it off.
ENABLE_OCR = os.getenv("ENABLE_OCR", "true").lower() == "true"
# A public demo: no password, sample documents only, no uploads.
DEMO_MODE = os.getenv("DEMO_MODE", "false").lower() == "true"
# Render sets this variable by itself.
ON_SERVER = bool(os.getenv("RENDER"))
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "").strip()
GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")
# Reads images online, where the server is too small to do it itself.
GROQ_VISION_MODEL = os.getenv("GROQ_VISION_MODEL", "qwen/qwen3.8-27b")
# Online, accounts and their files are kept in this Postgres database.
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
STORE_PATH = PROJECT_DIR / "data" / "store.db"
