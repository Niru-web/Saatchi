"""FastAPI server: the website, WhatsApp (whatsapp.py) and the Telegram bot in the background."""
from fastapi import FastAPI, Request
from fastapi.responses import Response

from . import storage
from .agent import SaatchiAgent

app = FastAPI(title="Saatchi agent")
agent = SaatchiAgent()


@app.get("/health")
def health():
    return {"status": "ok", "worker": agent.worker["business"]}


@app.get("/health/db")
def database_health():
    return storage.status()


import io
import qrcode
from app import config

@app.get("/profile/qr.png")
def worker_profile_qr(request: Request):
    img = qrcode.make(str(request.base_url).replace("http://", "https://", 1).rstrip("/") + "/profile")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return Response(content=buf.getvalue(), media_type="image/png")

import os
import threading
from telegram_bot import main as run_telegram_bot, pass_to_worker
from app import find_page, home, join_page, web, whatsapp, worker_page, workers

agent.pass_to_worker = pass_to_worker
web.add_to(app, agent)
home.add_to(app, workers.profile(workers.RAVI))
worker_page.add_to(app)
find_page.add_to(app, workers.profile(workers.RAVI))
join_page.add_to(app, workers.profile(workers.RAVI), web._own_page)
whatsapp.add_to(app, agent)

@app.on_event("startup")
def start_telegram_in_background():
    if os.getenv("TELEGRAM_BOT_TOKEN"):
        threading.Thread(target=run_telegram_bot, daemon=True).start()
