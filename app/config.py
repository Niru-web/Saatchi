"""Loads settings from the .env file."""
import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"

load_dotenv(BASE_DIR / ".env")

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
MONGODB_URI = os.getenv("MONGODB_URI", "").strip()
TWILIO_AUTH_TOKEN = os.getenv("TWILIO_AUTH_TOKEN", "")
TIMEZONE = os.getenv("TIMEZONE", "Asia/Kolkata")

# How many past messages the agent sees in each turn
RECENT_TURNS = 10
# How many knowledge chunks are added to the prompt
KNOWLEDGE_TOP_K = 3
