"""Loads settings from the .env file."""
import os
import re
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"

load_dotenv(BASE_DIR / ".env")

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
MONGODB_URI = os.getenv("MONGODB_URI", "").strip()

# WhatsApp, from the app dashboard of Meta. Without the first four it is off, see whatsapp.py
WHATSAPP_TOKEN = os.getenv("WHATSAPP_TOKEN", "").strip()
WHATSAPP_PHONE_NUMBER_ID = os.getenv("WHATSAPP_PHONE_NUMBER_ID", "").strip()
WHATSAPP_APP_SECRET = os.getenv("WHATSAPP_APP_SECRET", "").strip()
WHATSAPP_VERIFY_TOKEN = os.getenv("WHATSAPP_VERIFY_TOKEN", "").strip()
WHATSAPP_TEMPLATE = os.getenv("WHATSAPP_TEMPLATE", "").strip()
WHATSAPP_NUMBER = os.getenv("WHATSAPP_NUMBER", "").strip()


def valid_upi_id(value: str) -> str:
    """'name@bank', or '' when it is missing or mistyped: a wrong ID could send the money to somebody else."""
    value = value.strip()
    if value and not re.fullmatch(r"[A-Za-z0-9._-]{2,}@[A-Za-z][A-Za-z0-9.-]+", value):
        print("UPI_ID is not a valid UPI ID, so invoices have no payment QR")
        return ""
    return value


# Where customers pay the worker. Without it, invoices have no UPI ID and no QR
UPI_ID = valid_upi_id(os.getenv("UPI_ID", ""))

# The Telegram account that approves new workers. Without it, the sample worker's account (WORKER_CHAT_ID) does
ADMIN_CHAT_ID = os.getenv("ADMIN_CHAT_ID", "").strip()

TIMEZONE = os.getenv("TIMEZONE", "Asia/Kolkata")

# How many past messages the agent sees in each turn
RECENT_TURNS = 10
# How many knowledge chunks are added to the prompt
KNOWLEDGE_TOP_K = 3
