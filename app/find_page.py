"""/find: everybody who joined Saatchi, in sections by trade (somebody with two trades stands in both), with their verified ratings. Each card leads to the worker's own page.

Listed is who is active and confirmed a sign-up that said so ("listed"). The sample worker stands apart and is marked. No phone numbers,
no ranking: inside a section, who joined first comes first. Areas are whatever the workers wrote, and the search is over that text.
"""
import threading
import time
from html import escape

from fastapi import Request
from fastapi.responses import HTMLResponse
from pymongo.errors import PyMongoError

from . import countries, language, post_job, signup, site, storage, workers

FIND = "/find"
KEEP = 60  # seconds a list is used again: each worker's ratings are a question to the database
SHOWN = 3  # prices on a card

TEXTS = {
    language.ENGLISH: {
        "title": "Find a worker on Saatchi", "h1": "Find a worker", "lead": "See the price, ask and book on the worker's page. You need no account.",
        "search": "Area, name or work", "search_h": "For example: Tambaram", "nobody": "Nobody found for this. Try another word.",
        "empty": "No worker is listed yet.", "you": "Are you a worker?", "join": "Join Saatchi", "down": "The list cannot be shown right now. Please try again in a few minutes.",
        "new": "New, no ratings yet", "ratings": "out of 5, {n} ratings", "rating_1": "out of 5, 1 rating", "jobs": "{n} verified jobs", "jobs_1": "1 verified job",
        "other": "Other work", "all": "Price and booking", "sample": "Sample", "sample_p": "Not a real worker. Nobody comes for a booking made here.",
    },
    language.TANGLISH: {
        "title": "Saatchi-la worker thedunga", "h1": "Worker thedunga", "lead": "Worker-oda page-la vilai paarunga, kelunga, book pannunga. Account thevai illa.",
        "search": "Area, peyar illa velai", "search_h": "Example: Tambaram", "nobody": "Idhukku yaarum illa. Vera vaarthai podunga.",
        "empty": "Innum endha worker-um list-la illa.", "you": "Neenga worker-aa?", "join": "Saatchi-la serunga", "down": "List-a ippo kaatta mudiyala. Konja neram kazhichu try pannunga.",
        "new": "Pudhusu, innum rating illa", "ratings": "/ 5, {n} ratings", "rating_1": "/ 5, 1 rating", "jobs": "{n} verified jobs", "jobs_1": "1 verified job",
        "other": "Vera velai", "all": "Vilai and booking", "sample": "Sample", "sample_p": "Idhu nijamaana worker illa. Inga book pannina yaarum vara maattaanga.",
    },
    language.TAMIL: {
        "title": "Saatchi-யில் வேலையாளைத் தேடுங்கள்", "h1": "வேலையாளைத் தேடுங்கள்", "lead": "வேலையாளின் பக்கத்தில் விலை பாருங்கள், கேளுங்கள், புக் செய்யுங்கள். கணக்கு தேவையில்லை.",
        "search": "பகுதி, பெயர் அல்லது வேலை", "search_h": "ஆங்கில எழுத்தில், உதாரணம்: Tambaram", "nobody": "இதற்கு யாரும் இல்லை. வேறு சொல்லை முயற்சி செய்யுங்கள்.",
        "empty": "இன்னும் எந்த வேலையாளும் பட்டியலில் இல்லை.", "you": "நீங்கள் வேலையாளா?", "join": "Saatchi-யில் சேருங்கள்", "down": "பட்டியலை இப்போது காட்ட முடியவில்லை. சில நிமிடங்கள் கழித்து முயற்சி செய்யுங்கள்.",
        "new": "புதியவர், இன்னும் ரேட்டிங் இல்லை", "ratings": "/ 5, {n} ரேட்டிங்", "rating_1": "/ 5, 1 ரேட்டிங்", "jobs": "{n} உறுதியான வேலைகள்", "jobs_1": "1 உறுதியான வேலை",
        "other": "வேறு வேலை", "all": "விலை மற்றும் புக்கிங்", "sample": "மாதிரி", "sample_p": "இவர் உண்மையான வேலையாள் இல்லை. இங்கே புக் செய்தால் யாரும் வர மாட்டார்கள்.",
    },
    language.HINDI: {
        "title": "Saatchi पर कारीगर खोजिए", "h1": "कारीगर खोजिए", "lead": "कारीगर के पेज पर कीमत देखिए, पूछिए और बुक कीजिए। अकाउंट नहीं चाहिए।",
        "search": "इलाका, नाम या काम", "search_h": "अंग्रेज़ी अक्षरों में, जैसे: Tambaram", "nobody": "इसके लिए कोई नहीं मिला। दूसरा शब्द लिखिए।",
        "empty": "अभी सूची में कोई कारीगर नहीं है।", "you": "क्या आप कारीगर हैं?", "join": "Saatchi से जुड़िए", "down": "सूची अभी नहीं दिखाई जा सकती। कुछ मिनट बाद कोशिश कीजिए।",
        "new": "नए हैं, अभी कोई रेटिंग नहीं", "ratings": "/ 5, {n} रेटिंग", "rating_1": "/ 5, 1 रेटिंग", "jobs": "{n} पक्के काम", "jobs_1": "1 पक्का काम",
        "other": "और काम", "all": "कीमत और बुकिंग", "sample": "नमूना", "sample_p": "यह असली कारीगर नहीं है। यहाँ बुक करने पर कोई नहीं आएगा।",
    },
}

_lock = threading.Lock()
_kept: tuple[float, list[tuple[dict, dict]]] | None = None


def listed() -> list[tuple[dict, dict]]:
    """[(worker, their ratings)]. Of the ratings only numbers: the words of customers are on the worker's own page."""
    global _kept
    with _lock:  # one visitor reads, the others wait for it
        if not _kept or time.monotonic() - _kept[0] >= KEEP:
            found = []
            for worker in storage.all_docs("workers"):
                if worker.get("active") is True and worker.get("listed") is True and worker["id"] != workers.RAVI:
                    with workers.acting_for(worker["id"]):
                        found.append((worker, post_job.get_profile_stats()))
            _kept = time.monotonic(), found
        return _kept[1]


def _card(worker: dict, t: dict, lang: str, stats: dict | None, own: bool = False) -> str:
    country = worker.get("country") or countries.INDIA
    abroad = "" if country == countries.INDIA else f", {escape(countries.name(country))}"
    card, no_price = list(worker["rate_card"].values()), site.TEXTS[lang]["no_price"]
    prices = "".join(f'<li><span>{escape(site.word(s["label"], lang))}</span><b>{escape(no_price) if s["price"] is None else site.mark(worker) + str(s["price"])}</b></li>' for s in card[:SHOWN])
    if stats is None:
        rating = f'<p class="sample"><b>{escape(t["sample"])}</b> {escape(t["sample_p"])}</p>'
    else:
        n, done = stats["review_count"], stats["verified_count"]
        rating = f'<strong class="big">{stats["avg_rating"]}</strong> {escape((t["rating_1"] if n == 1 else t["ratings"]).format(n=n))}' if n else escape(t["new"])
        rating = f'<p class="stars">{rating}</p>' + (f'<p>{escape((t["jobs_1"] if done == 1 else t["jobs"]).format(n=done))}</p>' if done else "")
    words = " ".join([worker["business"], worker["trade"], worker["area"], countries.name(country), *(s["label"] for s in card)]).lower()
    return (f'<li class="card" data-words="{escape(words)}"><h3><a href="{site.page_url(worker)}?lang={lang}">{escape(worker["business"])}</a></h3>'
            f'<p class="area">{escape(worker["trade"] + ", " if own else "")}{escape(worker["area"])}{abroad}</p>{rating}<ul class="prices">{prices}</ul><p class="more" aria-hidden="true">{escape(t["all"])}</p></li>')


def _sections(t: dict, lang: str) -> tuple[str, str]:
    """(links to the sections, the sections)"""
    try:
        found = listed()
    except PyMongoError as e:
        print("Database error:", type(e).__name__)
        return "", f'<p class="none">{escape(t["down"])}</p>'
    if not found:
        return "", f'<p class="none">{escape(t["empty"])}</p>'
    links, parts = "", ""
    for n, trade in enumerate([*signup.TRADES, ""]):  # "": trades that the workers wrote themselves, which their cards show
        cards = [_card(w, t, lang, stats, own=not trade) for w, stats in found
                 if (trade in workers.trades(w) if trade else set(workers.trades(w)) - set(signup.TRADES))]
        if cards:
            name = escape(site.word(trade, lang) if trade else t["other"])
            links += f'<a href="#t{n}">{name} <span>{len(cards)}</span></a>'
            parts += f'<section id="t{n}" class="trade"><h2>{name}</h2><ul class="cards">{"".join(cards)}</ul></section>'
    return links, parts


def add_to(app, sample: dict) -> None:
    @app.get(FIND, response_class=HTMLResponse)
    def find_page(request: Request):
        lang = site.of_request(request)
        t = TEXTS[lang]
        links, sections = _sections(t, lang)
        html = site.render("find", sample, lang, FIND, t, links=links, sections=sections, sample_trade=escape(site.word(sample["trade"], lang)),
                           sample_card=_card(sample, t, lang, None), no_search="" if links else " hidden")
        return HTMLResponse(html, headers={"Cache-Control": "no-cache", "Vary": "Accept-Language"})
