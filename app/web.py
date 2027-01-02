"""The website chat: /chat and what the page calls.

A visitor is known only by a long random ID in a cookie. The database keeps its hash, so nobody can open a chat with what is
stored there. The worker's commands are not reachable from here: this file never calls telegram_bot.handle_command().
"""
import contextvars
import hashlib
import json
import re
import secrets
import threading
from datetime import datetime, timedelta
from urllib.parse import urlsplit

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, JSONResponse, Response
from pydantic import BaseModel, Field
from pymongo.errors import PyMongoError

import telegram_bot
from app import address_form, bookings, ticket

from . import address_check, approvals, calendar_tool, channels, cleanup, consent, contact_check, countries, language, language_menu, limits
from . import post_job, routing, same_service, signup, site, storage, web_chat, web_code, worker_only, worker_reply, workers

COOKIE = "__Host-saatchi"  # the browser then accepts it only with Secure, for this host and every path
COOKIE_DAYS = 365
MAX_BODY = 20_000
DAYS_SHOWN = 14
PER_DAY = 100  # messages of one customer
TURNS_AT_ONCE = 8
_HEADERS = {
    "Content-Security-Policy": "default-src 'none'; img-src 'self' data:; script-src 'self'; style-src 'self'; connect-src 'self'; font-src 'self'; "
                               "base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}

TEXTS = {
    language.ENGLISH: {
        "limit": "Too many messages at the moment.", "ai": "You can still book with \"Price and booking\" on this page.",
        "passed": "{worker} has received your message.",
        "not_passed": "This message did not reach {worker}. Please send it again in a few minutes.",
        "number": "Give your name and mobile number in the form below, and I will send your message to {worker}.",
        "no_price": "{worker} has no fixed price for this work, so I have asked. If the answer is yes, your booking is made and shown in this chat. Nothing is booked yet.",
        "approval": "This job is above {limit}, so {worker} must say OK first. I have asked. After the OK your booking is made and shown in this chat. Nothing is booked yet.",
        "waiting": "{worker} has not answered yet. The answer will come in this chat. Nothing is booked yet.",
        "wait": "Please wait for the answer to your last message.", "visitors": "Too many new visitors at the moment. Please try again in a few minutes.",
        "price": "The price has changed. Please open this page again.",
    },
    language.TANGLISH: {
        "limit": "Ippo romba messages vandhirukku.", "ai": "Indha page-la \"Vilai and booking\" moolama ippovum book pannalaam.",
        "passed": "Unga message {worker}-kitta poiduchu.",
        "not_passed": "Indha message {worker}-kitta pogala. Konjam neram kazhichu thirumba anuppunga.",
        "number": "Keezha irukka form-la unga peyar and mobile number kudunga, unga message-a {worker}-kitta anuppuren.",
        "no_price": "Indha velaikku {worker} fixed vilai podala, so kettuten. OK sonna udane book aagi indha chat-la varum. Innum book aagala.",
        "approval": "Indha velai {limit}-ku mela, so {worker} OK sollanum. Kettuten. OK sonna udane book aagi indha chat-la varum. Innum book aagala.",
        "waiting": "{worker} innum badhil sollala. Badhil indha chat-la varum. Innum book aagala.",
        "wait": "Munnadi anuppina message-ku badhil varum varai wait pannunga.", "visitors": "Ippo romba per varaanga. Konjam neram kazhichu try pannunga.",
        "price": "Vilai maariduchu. Indha page-a thirumba open pannunga.",
    },
    language.TAMIL: {
        "limit": "இப்போது அதிகமான செய்திகள் வந்துள்ளன.", "ai": "இந்தப் பக்கத்தில் \"விலை மற்றும் புக்கிங்\" மூலம் இப்போதும் புக் செய்யலாம்.",
        "passed": "உங்கள் செய்தி {worker} அவர்களிடம் சென்றுவிட்டது.",
        "not_passed": "இந்தச் செய்தி {worker} அவர்களிடம் செல்லவில்லை. சில நிமிடங்கள் கழித்து மீண்டும் அனுப்புங்கள்.",
        "number": "கீழே உள்ள படிவத்தில் உங்கள் பெயரையும் மொபைல் எண்ணையும் கொடுங்கள், உங்கள் செய்தியை {worker} அவர்களிடம் அனுப்புகிறேன்.",
        "no_price": "இந்த வேலைக்கு {worker} நிலையான விலை சொல்லவில்லை, அதனால் கேட்டுவிட்டேன். சரி சொன்னதும் புக் ஆகி இந்த சாட்டில் வரும். இன்னும் புக் ஆகவில்லை.",
        "approval": "இந்த வேலை {limit}-க்கு மேல், அதனால் முதலில் {worker} சரி சொல்ல வேண்டும். கேட்டுவிட்டேன். சரி சொன்னதும் புக் ஆகி இந்த சாட்டில் வரும். இன்னும் புக் ஆகவில்லை.",
        "waiting": "{worker} இன்னும் பதில் சொல்லவில்லை. பதில் இந்த சாட்டில் வரும். இன்னும் புக் ஆகவில்லை.",
        "wait": "முந்தைய செய்திக்கு பதில் வரும் வரை காத்திருங்கள்.", "visitors": "இப்போது அதிகமானோர் வருகிறார்கள். சில நிமிடங்கள் கழித்து முயற்சி செய்யுங்கள்.",
        "price": "விலை மாறிவிட்டது. இந்தப் பக்கத்தை மீண்டும் திறக்கவும்.",
    },
    language.HINDI: {
        "limit": "अभी बहुत ज़्यादा संदेश आए हैं।", "ai": "इस पेज पर \"कीमत और बुकिंग\" से आप अभी भी बुक कर सकते हैं।",
        "passed": "आपका संदेश {worker} को मिल गया है।",
        "not_passed": "यह संदेश {worker} तक नहीं पहुँचा। कुछ मिनट बाद फिर से भेजिए।",
        "number": "नीचे के फ़ॉर्म में अपना नाम और मोबाइल नंबर दीजिए, मैं आपका संदेश {worker} को भेज दूँगा।",
        "no_price": "इस काम के लिए {worker} ने तय कीमत नहीं बताई है, इसलिए मैंने पूछ लिया है। हाँ मिलते ही बुकिंग हो जाएगी और इसी चैट में दिखेगी। अभी बुकिंग नहीं हुई है।",
        "approval": "यह काम {limit} से ऊपर है, इसलिए पहले {worker} की मंज़ूरी चाहिए। मैंने पूछ लिया है। मंज़ूरी मिलते ही बुकिंग हो जाएगी और इसी चैट में दिखेगी। अभी बुकिंग नहीं हुई है।",
        "waiting": "{worker} ने अभी जवाब नहीं दिया है। जवाब इसी चैट में आएगा। अभी बुकिंग नहीं हुई है।",
        "wait": "पिछले संदेश के जवाब का इंतज़ार कीजिए।", "visitors": "अभी बहुत से लोग आ रहे हैं। कुछ मिनट बाद कोशिश कीजिए।",
        "price": "कीमत बदल गई है। यह पेज फिर से खोलिए।",
    },
}


class _Sent(BaseModel):
    cid: str = Field(min_length=8, max_length=64)  # the same again when the page repeats a sending
    lang: str = language.ENGLISH  # of the page
    after: int = 0  # the newest message the page has
    agreed: bool = False  # they said yes to the notice of consent.py


class _Message(_Sent):
    text: str = Field(min_length=1, max_length=1000)


class _Tap(_Sent):
    data: str = Field(max_length=100)


class _Contact(_Sent):
    name: str = Field(max_length=200)
    phone: str = Field(max_length=40)


class _Place(BaseModel):
    door: str = Field("", max_length=60)
    building: str = Field("", max_length=60)
    street: str = Field("", max_length=80)
    area: str = Field("", max_length=50)
    landmark: str = Field("", max_length=60)
    pin: str = Field("", max_length=10)


class _Booking(_Sent):
    service: str = Field(max_length=40)
    quantity: int = Field(ge=1, le=20)
    date: str = Field(pattern=r"^\d{4}-\d\d-\d\d$")
    time: str = Field(pattern=r"^\d\d:\d\d$")
    place: _Place | None = None  # the address form
    address: str = Field("", max_length=400)  # or the saved address that the page showed, after "Same address"
    total: int  # what the page showed


class _Move(_Sent):
    job_id: str = Field(max_length=20)
    date: str = Field(pattern=r"^\d{4}-\d\d-\d\d$")
    time: str = Field(pattern=r"^\d\d:\d\d$")


class _Language(_Sent):
    pass


def _id_of(token: str) -> str:
    return f"{channels.WEB}:{hashlib.sha256(token.encode()).hexdigest()[:40]}"


def _hours(service: str, quantity: int) -> float:
    return workers.job_hours(me(), [{"service_key": service, "quantity": quantity}])


def _ip(request: Request) -> str:
    """Render is behind Cloudflare, which sets this one itself. X-Forwarded-For can be made up by the visitor."""
    return request.headers.get("cf-connecting-ip") or (request.client.host if request.client else "")


def _refuse(status: int, lang: str, kind: str) -> HTTPException:
    return HTTPException(status, TEXTS[lang if lang in language.ALL else language.ENGLISH][kind])


def _own_page(request: Request) -> None:
    """Other websites cannot send in the customer's name."""
    if urlsplit(request.headers.get("origin", "")).netloc != request.headers.get("host") \
            or not request.headers.get("content-type", "").startswith("application/json"):
        raise HTTPException(403, "Not allowed")


_profile = contextvars.ContextVar("profile")  # of the worker this request is about, read once


def me() -> dict:
    return _profile.get()


def cookie() -> str:
    """One for each worker, so a visitor of two workers has two chats that nobody can connect."""
    worker_id = workers.current_id()
    return COOKIE if worker_id == workers.RAVI else f"{COOKIE}-{worker_id}"


def add_to(app, agent) -> None:
    router = APIRouter()
    per_minute = limits.Window(10, 60)
    buttons_per_minute = limits.Window(30, 60)
    per_address = limits.Window(60, 60)  # many phones of one mobile network can share an address
    new_visitors = limits.Window(100, 3600)
    slots_per_address = limits.Window(240, 60)
    to_worker, to_worker_all = limits.Window(3, 3600), limits.Window(30, 3600)
    turns = threading.BoundedSemaphore(TURNS_AT_ONCE)
    running, running_lock = set(), threading.Lock()
    pdf_lock = threading.Lock()

    def known(request: Request) -> str | None:
        """The visitor's ID, only when this server gave it out."""
        token = request.cookies.get(cookie(), "")
        if not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
            return None
        return _id_of(token) if web_chat.get(_id_of(token)) else None

    def visitor(request: Request, response: Response, body: _Sent) -> str:
        """Nothing is saved for somebody who has not agreed: the page then shows the notice and sends the same again."""
        token, customer, lang = request.cookies.get(cookie(), ""), known(request), body.lang
        agreed = consent.given(web_chat.get(customer) if customer else None)
        if not agreed and not body.agreed:
            raise HTTPException(428, "consent")
        if not customer:
            if not new_visitors.take(_ip(request)):
                raise _refuse(429, lang, "visitors")
            token = secrets.token_urlsafe(32)
            customer = _id_of(token)
            web_chat.create(customer)
        if not agreed:
            storage.change_if("web_chats", customer, {}, {"consent": consent.stamp()})
        response.set_cookie(cookie(), token, max_age=COOKIE_DAYS * 86400, secure=True, httponly=True, samesite="strict", path="/")
        return customer

    def saved_address(record: dict | None) -> str:
        """To offer again. '' for a customer without a booking, and when the door number or area is missing in it."""
        address = ((record or {}).get("jobs") and record.get("address")) or ""
        return "" if not address or address_form.missing(address, me()) else address

    def answer(customer: str | None, after: int = 0) -> dict:
        chat = web_chat.get(customer) if customer else None
        record = storage.get("customers", customer) if customer else None
        return {
            "messages": [{k: m[k] for k in ("n", "role", "text", "at", "buttons", "invoice", "kind") if k in m} for m in (chat or {}).get("messages", []) if m["n"] > after],
            # Buttons that are still open, also of older messages
            "open": [m["n"] for m in (chat or {}).get("messages", []) if m["buttons"]],
            "form": (chat or {}).get("form", ""), "language": language.chosen(record), "address": saved_address(record), "has_contact": bool((record or {}).get("contact")),
        }

    def words(customer: str, text: str = "", lang: str = "") -> dict:
        record = storage.get("customers", customer)
        if not record and not language.detect(text) and lang in language.ALL:
            return TEXTS[lang]
        return TEXTS[language.of_customer(record, text)]

    def tell_worker(customer: str, text: str) -> bool:
        """A message the assistant could not handle. Waits for a number first: without it the worker could not answer."""
        record = storage.get("customers", customer) or {}
        if not record.get("contact"):
            web_chat.hold(customer, text)
            return False
        if not to_worker.take(customer) or not to_worker_all.take():
            return False
        return telegram_bot.pass_to_worker(record.get("name") or "", contact_check.worker_line(record), text, customer)

    def send_held(customer: str) -> str:
        """There is a number now: the messages that waited for it go to the worker. Returns what to add to the reply."""
        texts = words(customer)
        return "".join("\n\n" + texts["passed" if tell_worker(customer, held) else "not_passed"].format(worker=me()["name"]) for held in web_chat.take_held(customer))

    def use_code(customer: str, code: str, lang: str) -> tuple:
        """They are a customer of Telegram or WhatsApp too, see web_code.py."""
        phone, wrong = web_code.use(customer, code)
        if not phone:
            return web_code.TEXTS[lang][wrong].format(worker=me()["name"]), "", None
        check = contact_check.current(storage.get("customers", customer) or {}) or {}
        waited = "booking" in check
        reply = agent.give_phone(customer, check.get("name") or "", phone, True)
        if not waited:  # instead of "your number is saved"
            reply = bookings.list_text(customer, lang)
        return f"{web_code.TEXTS[lang]['linked']}\n\n{reply}{send_held(customer)}", agent.buttons, ""

    def turn(customer: str, body: _Sent, shown: str, tasks: BackgroundTasks, act, tapped: str = "") -> dict:
        """act() -> (reply, buttons, form or None[, job ID of an invoice]). One at a time for each customer."""
        with running_lock:
            free = customer not in running
            if free:
                running.add(customer)
        if not free:
            if any(m["cid"] == body.cid for m in (web_chat.get(customer) or {}).get("messages", [])):
                return answer(customer, body.after)  # the page sent it again, and the answer is on its way
            raise _refuse(409, body.lang, "wait")
        try:
            if web_chat.said(customer, shown, body.cid, tapped):
                jobs = []
                try:
                    agent.new_jobs = []
                    reply, buttons, form, *invoice = act()
                    jobs = list(agent.new_jobs)
                except Exception as e:
                    print("Website chat error:", type(e).__name__)
                    jobs = list(agent.new_jobs)
                    reply, buttons, form = telegram_bot.error_text(telegram_bot.PROBLEM, customer, shown), "", None
                    invoice = []
                if len(jobs) == 1:
                    buttons = ticket.buttons(jobs[0], language.of_customer(storage.get("customers", customer), shown))
                tasks.add_task(after_turn, shown, jobs)
                web_chat.reply(customer, reply, buttons, form, *invoice, kind="slip" if jobs else "")
            return answer(customer, body.after)
        finally:
            with running_lock:
                running.discard(customer)

    def after_turn(shown: str, jobs: list[str]) -> None:
        """What the worker must know at once. The Telegram loop tries again what did not work here."""
        if jobs:
            telegram_bot.notify_worker(shown, jobs)
        try:
            telegram_bot.send_waiting()
        except Exception as e:
            print("Worker requests check failed:", type(e).__name__)

    def contact_form() -> str | None:
        """None: leave the form as it is."""
        return "contact" if agent.needs_contact else None

    def use_page_language(customer: str, lang: str) -> None:
        """They fill in a form they read in this language, so there is no message to see it from."""
        if lang in language.ALL and not language.chosen(storage.get("customers", customer)):
            language_menu.save(customer, lang)

    def check_buttons(customer: str, lang: str) -> None:
        if not buttons_per_minute.take(customer):
            raise _refuse(429, lang, "limit")

    @router.get("/chat", response_class=HTMLResponse)
    def chat_page(request: Request):
        lang = site.of_request(request)
        worker = me()
        card = [{"key": k, "price": v["price"], "names": {lang: site.word(v["label"], lang) for lang in language.ALL}}
                for k, v in worker["rate_card"].items()]
        all_texts = {lang: {**site.texts(worker, lang), "worker": worker_reply.FROM_WORKER[lang].format(worker=worker["name"])}
                     for lang in language.ALL}
        notice = {lang: {"consent": "\n\n".join(filter(None, (consent.sample_note(lang), consent.notice(lang), consent.TEXTS[lang]["ask"]))),
                         "agree": consent.TEXTS[lang]["yes"], "refuse": consent.TEXTS[lang]["no"], "privacy": consent.TEXTS[lang]["more"]} for lang in language.ALL}
        choices = {lang: {k: address_check.TEXTS[lang][k] for k in (address_check.SAME, address_check.OTHER)} for lang in language.ALL}
        data = {"texts": {lang: {**all_texts[lang], **choices[lang], **notice[lang]} for lang in language.ALL}, "codes": site.CODES, "card": card, "lang": lang, "chosen": "lang" in request.query_params,
                "base": site.chat_url(worker), "money": countries.mark(workers.country()).replace(" ", "\u00a0"), "zone": workers.tz().key, "india": workers.in_india()}
        return HTMLResponse(site.render("chat", worker, lang, site.CHAT, data=site.json_data(data)),
                            headers={"Cache-Control": "no-cache", "Vary": "Accept-Language"})

    @router.get("/static/{name:path}")
    def static_file(name: str):
        return site.send_file(name)

    @router.get("/chat/state")
    def state(request: Request, after: int = 0):
        return answer(known(request), after)

    @router.get("/chat/invoice/{job_id}.pdf")
    def invoice(job_id: str, request: Request):
        """Only for the customer of this job, and only after CONFIRM. Made again each time: Render does not keep files."""
        customer, record = known(request), storage.get("work_records", job_id)
        if not customer or not record or record["customer_chat_id"] != customer or not record.get("verified_at"):
            raise HTTPException(404, "No such invoice")
        with pdf_lock:
            pdf = post_job.generate_pdf_invoice(record).read_bytes()
        return Response(pdf, media_type="application/pdf",
                        headers={"Content-Disposition": f'attachment; filename="INV-{record["job_id"]}.pdf"'})

    def offer(date: str, lang: str, free_on) -> dict:
        """The days to choose from, and the free times of one. free_on(date) -> ["09:00", ...]"""
        today = datetime.now(workers.tz()).date()
        days = [today + timedelta(days=n) for n in range(DAYS_SHOWN)]
        days = [d for d in days if d.strftime("%a") in me()["working_hours"]["days"]]
        free = []
        for day in [d for d in days if d.isoformat() == date] if date else days:
            date = day.isoformat()
            free = free_on(date)
            if free:  # without a date: the first day with a free time
                break
        return {"days": [{"date": d.isoformat(), "label": language.day_text(d, lang)} for d in days], "date": date,
                "slots": [{"time": s, "label": language.clock(s)} for s in free]}

    @router.get("/chat/slots")
    def slots(request: Request, service: str, quantity: int = 1, date: str = "", lang: str = language.ENGLISH):
        if service not in me()["rate_card"] or not 1 <= quantity <= 20:
            raise HTTPException(422, "Unknown service or quantity")
        if not slots_per_address.take(_ip(request)):
            raise _refuse(429, lang, "limit")
        return offer(date, lang, lambda day: calendar_tool.free_slots(me(), day, _hours(service, quantity)).get("slots", []))

    @router.post("/chat/language", dependencies=[Depends(_own_page)])
    def choose_language(body: _Language, request: Request, response: Response):
        if body.lang not in language.ALL:
            raise HTTPException(422, "Unknown language")
        customer = visitor(request, response, body)
        check_buttons(customer, body.lang)
        language_menu.save(customer, body.lang)
        return answer(customer, body.after)

    @router.post("/chat/message", dependencies=[Depends(_own_page)])
    def message(body: _Message, request: Request, response: Response, tasks: BackgroundTasks):
        text = body.text.strip()
        if not text:
            raise HTTPException(422, "Empty message")
        customer = visitor(request, response, body)

        def not_handled(first: str, ai_hint: bool) -> tuple:
            texts = words(customer, text, body.lang)
            passed = tell_worker(customer, text)
            number = not (storage.get("customers", customer) or {}).get("contact")
            lines = [first or texts["limit"], texts["passed" if passed else "number" if number else "not_passed"]]
            return "\n\n".join(lines + [texts["ai"]] * ai_hint).format(worker=me()["name"]), "", "contact" if number else None

        def act():
            command, code = worker_only.command_name(text), web_code.typed(text)
            if code:
                record = storage.get("customers", customer)
                return use_code(customer, code, language.of_customer(record) if record or body.lang not in language.ALL else body.lang)
            asked = cleanup.asked_by_customer(customer, text, body.lang if body.lang in language.ALL else "")
            if asked:
                return asked, "", None
            if command in language_menu.COMMANDS:
                return language_menu.ASK, language_menu.buttons(), None
            # A finished job, in the same order as on Telegram: PAID, commands, CONFIRM and rating
            is_paid, job_id = worker_only.parse_paid(text)
            paid = telegram_bot.customer_paid(customer, job_id, me()["name"]) if is_paid else ""
            if paid:
                return paid, "", None
            if command in worker_only.COMMANDS or job_id:
                return worker_only.customer_text("refused", storage.get("customers", customer), me()["name"]), "", None
            handled, reply, pdf = post_job.handle_customer_post_job_reply(customer, text)
            if handled:
                return reply, "", None, pdf.stem.removeprefix("INV-") if pdf else ""
            today = datetime.now(workers.tz()).date().isoformat()
            sent = sum(m["role"] == "customer" and m["at"][:10] == today for m in web_chat.get(customer)["messages"])
            allowed = [per_minute.take(customer), per_address.take(_ip(request)), sent <= PER_DAY]
            if not all(allowed) or not turns.acquire(blocking=False):
                return not_handled("", True)
            try:
                passed = []

                def pass_on(name, sender, message, customer_id):
                    passed.append(tell_worker(customer, message))
                    return passed[-1]
                reply = agent.handle_message(customer, text, pass_on=pass_on)
                form = contact_form()
                if passed:
                    texts = words(customer, text, body.lang)
                    if not passed[0] and not (storage.get("customers", customer) or {}).get("contact"):
                        reply, form = f"{reply}\n\n{texts['number']}".format(worker=me()["name"]), "contact"
                    reply += f"\n\n{texts['ai']}"
                return reply, agent.buttons, form
            finally:
                turns.release()
        return turn(customer, body, text, tasks, act)

    @router.post("/chat/book", dependencies=[Depends(_own_page)])
    def book(body: _Booking, request: Request, response: Response, tasks: BackgroundTasks):
        """Price, time and address chosen on the page. No AI, so this works when the Gemini limit is reached."""
        service = me()["rate_card"].get(body.service)
        if not service or (service["price"] or 0) * body.quantity != body.total:
            raise _refuse(409, body.lang, "price")
        try:
            day = datetime.strptime(f"{body.date} {body.time}", "%Y-%m-%d %H:%M")
        except ValueError:
            raise HTTPException(422, "Not a date")
        page = site.TEXTS[body.lang if body.lang in language.ALL else language.ENGLISH]
        if body.place:
            parts = {k: address_form.clean(v) for k, v in body.place.model_dump().items()}
            wrong = address_form.problem(parts)
            if wrong:
                raise HTTPException(422, page[f"e_{wrong}"])
            address = address_form.join(parts)
        else:
            address = saved_address(storage.get("customers", known(request) or ""))
            if not address or address != body.address:
                raise HTTPException(422, page["pick_address"])
        customer = visitor(request, response, body)
        check_buttons(customer, body.lang)
        use_page_language(customer, body.lang)
        lang = language.of_customer(storage.get("customers", customer))
        shown = f"{service['label']} x{body.quantity}{f', {workers.money(body.total)}' if service["price"] else ''}\n{language.day_text(day, lang)}, {language.clock(body.time)}\n{address}"

        def act():
            texts = TEXTS[lang]
            reply = agent.book_items(customer, shown, [{"service_key": body.service, "quantity": body.quantity}], body.date, body.time,
                                     _hours(body.service, body.quantity), address,
                                     {k: texts[k].format(worker=me()["name"], limit=workers.money(me().get("auto_approve_limit", 2000)))
                                      for k in ("approval", "no_price", "waiting")})
            return reply, agent.buttons, contact_form()
        return turn(customer, body, shown, tasks, act)

    @router.post("/chat/contact", dependencies=[Depends(_own_page)])
    def contact(body: _Contact, request: Request, response: Response, tasks: BackgroundTasks):
        lang = body.lang if body.lang in language.ALL else language.ENGLISH
        name, phone = contact_check.clean_name(body.name), contact_check.mobile(body.phone)
        if not name or not phone:
            raise HTTPException(422, contact_check.TEXTS[lang]["bad_phone" if name else "bad_name"])
        customer = visitor(request, response, body)
        check_buttons(customer, lang)
        use_page_language(customer, lang)
        return turn(customer, body, f"{name}, {contact_check.spaced(phone)}", tasks, lambda: (*agent.give_contact(customer, name, phone), ""))

    @router.post("/chat/tap", dependencies=[Depends(_own_page)])
    def tap(body: _Tap, request: Request, response: Response, tasks: BackgroundTasks):
        customer = known(request)
        buttons = [b for m in (web_chat.get(customer) if customer else {"messages": []})["messages"] for b in m["buttons"]]
        label = next((b["text"] for b in buttons if b["data"] == body.data), None)
        if label is None:  # only a button that this chat showed, and only once
            return answer(customer, body.after)
        visitor(request, response, body)  # the cookie lasts longer
        check_buttons(customer, body.lang)
        query = {"data": body.data}

        def act():
            kind, _, value = body.data.partition(":")
            if language_menu.is_tap(query) and value in language.ALL:
                language_menu.save(customer, value)
                return language_menu.saved_text(value), "", None
            found = contact_check.parse_tap(query)
            if found:
                yes, reply = agent.contact_tap(customer, *found)
                if yes:
                    reply += send_held(customer)
                return reply, agent.buttons, "" if yes else contact_form()
            found = ticket.parse_tap(query)
            if found:
                return agent.ticket_tap(customer, label, *found), agent.buttons, None
            for check in (address_check, same_service):
                found = check.parse_tap(query)
                if found:
                    return agent.booking_tap(customer, check, *found)[1], agent.buttons, contact_form()
            raise ValueError("unknown button")
        return turn(customer, body, label, tasks, act, tapped=body.data)

    def own_booking(customer: str | None, job_id: str) -> dict | None:
        return next((e for e in bookings.upcoming(customer) if e["id"] == job_id), None) if customer else None

    @router.get("/chat/move-slots")
    def move_slots(request: Request, job_id: str, date: str = "", lang: str = language.ENGLISH):
        """Free times for a booking of this visitor, which keeps its length. Its own time now is not offered."""
        if not slots_per_address.take(_ip(request)):
            raise _refuse(429, lang, "limit")
        customer = known(request)
        event = own_booking(customer, job_id)
        lang = lang if lang in language.ALL else language.ENGLISH
        if not event:
            raise HTTPException(404, bookings.status_text(customer or "", lang))
        hours = (datetime.fromisoformat(event["end"]) - datetime.fromisoformat(event["start"])).total_seconds() / 3600
        return offer(date, lang, lambda day: [s for s in calendar_tool.free_slots(me(), day, hours, event["id"]).get("slots", [])
                                              if f"{day}T{s}" != event["start"][:16]])

    @router.post("/chat/move", dependencies=[Depends(_own_page)])
    def move(body: _Move, request: Request, response: Response, tasks: BackgroundTasks):
        """The time chosen after "Change time". The rules are in bookings.move()."""
        customer = known(request)
        if not customer:
            raise HTTPException(404, "No such booking")
        try:
            day = datetime.strptime(f"{body.date} {body.time}", "%Y-%m-%d %H:%M")
        except ValueError:
            raise HTTPException(422, "Not a date")
        visitor(request, response, body)
        check_buttons(customer, body.lang)
        lang = language.of_customer(storage.get("customers", customer))
        shown = f"{site.TEXTS[lang]['move']}: {language.day_text(day, lang)}, {language.clock(body.time)}"
        return turn(customer, body, shown, tasks, lambda: (agent.ticket_tap(customer, shown, ticket.MOVE, body.job_id, body.date, body.time), agent.buttons, None),
                    tapped=f"ticket:{ticket.MOVE}:{body.job_id}")

    @app.middleware("http")
    async def guard(request: Request, call_next):
        if request.url.path not in (site.HOME, site.WORKER, "/qr.png", "/join", "/find") and not request.url.path.startswith(("/chat", "/static")):
            return await call_next(request)
        size = request.headers.get("content-length", "")
        if request.method == "POST" and (not size.isdecimal() or int(size) > MAX_BODY):
            return JSONResponse({"detail": "Too long"}, 413)
        try:
            response = await call_next(request)
        except PyMongoError as e:
            print("Database error:", type(e).__name__)
            response = JSONResponse({"detail": ""}, 503)
        response.headers.setdefault("Cache-Control", "no-store")
        for key, value in _HEADERS.items():
            response.headers[key] = value
        return response

    @app.middleware("http")
    async def whose(request: Request, call_next):
        """Whose page this is: /<worker>, /<worker>/chat and everything below it, otherwise Ravi's. /w/<worker> is the same page, for
        links given out earlier. The rest of the code sees the address without the worker, and only this worker's data. Added last, so it is around everything else."""
        worker_id, path = workers.RAVI, request.url.path
        first = path[1:].partition("/")[0].lower()
        named = first not in workers.RESERVED and first != site.WORKER[1:] and re.fullmatch(r"[a-z0-9][a-z0-9-]{1,39}", first)
        if path.startswith("/w/") or named:
            worker_id, slash, rest = path[1 if named else 3:].partition("/")
            worker_id = worker_id.lower()  # a phone writes the first letter large
            path = slash + rest if rest else site.WORKER
            try:
                found = (path in (site.WORKER, "/qr.png", site.CHAT) or path.startswith(site.CHAT + "/")) \
                    and await run_in_threadpool(routing.is_open, worker_id)
            except PyMongoError as e:
                print("Database error:", type(e).__name__)
                return HTMLResponse("Please try again in a few minutes.", 503, _HEADERS)
            if not found:
                return HTMLResponse(f"<!DOCTYPE html><meta name=viewport content=\"width=device-width\"><title>Saatchi</title><p>"
                                    f"{signup.NO_LINK.replace(chr(10), '<p>')}<p><a href=\"/\">Saatchi</a>", 404, _HEADERS)
            request.scope.update(path=path, raw_path=path.encode())
        with workers.acting_for(worker_id):
            token = _profile.set(await run_in_threadpool(workers.current))
            try:
                return await call_next(request)
            finally:
                _profile.reset(token)

    app.include_router(router)
