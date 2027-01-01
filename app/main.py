"""FastAPI server: the website, WhatsApp (whatsapp.py) and the Telegram bot in the background."""
from fastapi import FastAPI, Request
from fastapi.responses import Response

from . import alerts, caretaker, storage
from .agent import SaatchiAgent

app = FastAPI(title="Saatchi agent")
agent = SaatchiAgent()


@app.get("/health")
def health():
    return {"status": "ok", "worker": agent.worker["business"]}


@app.get("/health/bot")
def bot_health(response: Response):
    """Asked every 30 minutes by .github/workflows/watch.yml."""
    parts = alerts.health()
    response.status_code = 200 if parts["ok"] else 503
    return parts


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
import time
import telegram_bot
from telegram_bot import pass_to_worker
from app import find_page, home, join_page, web, whatsapp, worker_page, workers

agent.pass_to_worker = pass_to_worker
web.add_to(app, agent)
home.add_to(app, workers.profile(workers.RAVI))
worker_page.add_to(app)
find_page.add_to(app, workers.profile(workers.RAVI))
join_page.add_to(app, workers.profile(workers.RAVI), web._own_page)
whatsapp.add_to(app, agent)

def run_bot():
    """Starts the bot again when it stops with an error. Without this nobody would answer until the next deploy."""
    while True:
        try:
            telegram_bot.main()
        except Exception as e:
            print("The bot stopped:", type(e).__name__)
            alerts.problem("bot", f"Bot oru error-aala ninnuduchu ({type(e).__name__}). Naan 30 second-la thirumba start pannuren.")
        time.sleep(30)


@app.on_event("startup")
def start_telegram_in_background():
    if os.getenv("TELEGRAM_BOT_TOKEN"):
        alerts.beat(alerts.TELEGRAM)  # time to start
        alerts.beat(alerts.REMINDERS)
        alerts.send = telegram_bot.tell_admin
        threading.Thread(target=run_bot, daemon=True).start()
        threading.Thread(target=caretaker.run_forever, args=(telegram_bot.send_file, telegram_bot.admin_chat), daemon=True).start()
