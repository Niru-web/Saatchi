from html import escape
"""FastAPI server. Twilio calls POST /webhook/whatsapp for every WhatsApp message."""
from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import Response
from pymongo.errors import PyMongoError
from twilio.request_validator import RequestValidator
from twilio.twiml.messaging_response import MessagingResponse

from . import config, storage
from .agent import SaatchiAgent

app = FastAPI(title="Saatchi agent")
agent = SaatchiAgent()


@app.get("/")
def health():
    return {"status": "ok", "worker": agent.worker["business"]}


@app.get("/health/db")
def database_health():
    return storage.status()


@app.post("/webhook/whatsapp")
async def whatsapp_webhook(request: Request, From: str = Form(...), Body: str = Form("")):
    if config.TWILIO_AUTH_TOKEN:
        form = dict(await request.form())
        signature = request.headers.get("X-Twilio-Signature", "")
        url = str(request.url).replace("http://", "https://", 1) if request.headers.get("x-forwarded-proto") == "https" else str(request.url)
        if not RequestValidator(config.TWILIO_AUTH_TOKEN).validate(url, form, signature):
            raise HTTPException(status_code=403, detail="Invalid Twilio signature")

    text = Body.strip() or "(empty message)"
    reply = agent.handle_message(From, text, From.replace("whatsapp:", ""))

    twiml = MessagingResponse()
    twiml.message(reply)
    return Response(content=str(twiml), media_type="application/xml")

import io
import json
import qrcode
from fastapi.responses import HTMLResponse, Response
from app import config
from app.post_job import get_profile_stats

@app.get("/profile/qr.png")
def worker_profile_qr(request: Request):
    img = qrcode.make(str(request.base_url).replace("http://", "https://", 1).rstrip("/") + "/profile")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return Response(content=buf.getvalue(), media_type="image/png")

@app.get("/profile", response_class=HTMLResponse)
def worker_public_profile():
    worker_file = config.DATA_DIR / "worker.json"
    worker = json.loads(worker_file.read_text(encoding="utf-8")) if worker_file.exists() else {}
    try:
        stats = get_profile_stats()
    except PyMongoError as e:
        print("Database error:", type(e).__name__)
        raise HTTPException(status_code=503, detail="Profile is not available right now. Please try again soon.")
    rating_text = (f"{stats['avg_rating']}/5 ({stats['review_count']} reviews)"
                   if stats["review_count"] else "No ratings yet")
    reviews_html = "".join(
        f"<li><b>{escape(str(r.get('customer_name') or 'Customer').split(' ')[0])}</b> ({r.get('rating')}/5 ⭐) — {escape(str(r.get('service') or ''))}: <i>\"{escape(str(r.get('review') or ''))}\"</i></li>"
        for r in stats["recent_reviews"]
    ) or "<li>No reviews yet</li>"

    return f"""
    <html>
    <head><title>{worker.get('name', 'Ravi Kumar')} - Saatchi Verified Profile</title></head>
    <body style="font-family: sans-serif; max-width: 600px; margin: 40px auto; padding: 20px; border: 1px solid #ddd; border-radius: 12px;">
        <h2>🛠️ {worker.get('name', 'Ravi Kumar')} — {worker.get('trade', 'Electrician')}</h2>
        <p><b>Service Areas:</b> {', '.join(worker.get('areas', ['Chennai']))}</p>
        <p><b>✅ Verified Jobs Completed:</b> {stats['verified_count']} &nbsp;|&nbsp; <b>⭐ Rating:</b> {rating_text}</p>
        <p><a href="/chat">See prices and book a visit</a></p>
        <hr/>
        <h3>Recent Verified Customer Reviews</h3>
        <ul>{reviews_html}</ul>
        <hr/>
        <h3>Share Profile QR Code</h3>
        <img src="/profile/qr.png" width="160" height="160" alt="Profile QR"/>
        <p style="color: #666; font-size: 12px;">Powered by Saatchi 24/7 AI Admin Agent</p>
    </body>
    </html>
    """
import os
import threading
from telegram_bot import main as run_telegram_bot, pass_to_worker
from app import web

agent.pass_to_worker = pass_to_worker
web.add_to(app, agent)

@app.on_event("startup")
def start_telegram_in_background():
    if os.getenv("TELEGRAM_BOT_TOKEN"):
        threading.Thread(target=run_telegram_bot, daemon=True).start()
