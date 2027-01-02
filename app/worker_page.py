"""/<worker>, the page of a worker, and /ravi, an example with the sample worker. Facts come from the worker's profile and the verified jobs.
Rules like the warranty come from data/knowledge/policies.md and faq.md and are only the sample's: the others never said them, so their page leaves them out.
Nothing else may be claimed here: no reviews, numbers or promises that are not in the project."""
import io
from html import escape

import qrcode
from fastapi import Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from pymongo.errors import PyMongoError

from . import channels, language, post_job, site, workers

TEXTS = {
    language.ENGLISH: {
        "example": "Example: a worker's page made by Saatchi", "about": "About Saatchi",
        "home_title": "{name}, electrician in {city}", "lead": "Switch on the work you need, see the labour price, and pick a time.",
        "rates": "Labour prices", "rates_p": "For labour only. Parts are billed at the shop price, and the final price is confirmed on site.",
        "real_title": "{name}, {areas}", "u_job": "per job", "telegram": "Write on Telegram",
        "u_visit": "per visit", "u_fan": "per fan", "u_point": "per point", "u_MCB": "per MCB", "u_inverter": "per inverter",
        "warranty": "30-day labour warranty", "warranty_p": "If the same problem comes back within 30 days, {first} fixes it at no labour cost.",
        "pay": "Pay when the job is finished", "pay_p": "UPI, GPay, PhonePe or cash.",
        "visit": "{first} looks first, then gives a price", "visit_p": "The Rs. {visit} visit charge is waived if you go ahead with the work the same day.",
        "w_full house rewiring": "Full house rewiring", "w_earthing": "Earthing", "w_short circuit tracing": "Short circuit tracing", "w_meter shifting": "Meter shifting",
        "how": "How booking works", "h1": "Price", "h1_p": "Choose the work and how many. The total labour price is there at once.",
        "h2": "Time", "h2_p": "Pick a free time from {first}'s calendar.", "h3": "Address", "h3_p": "Say where the work is, and give your name and mobile number.",
        "h4": "Booked", "h4_p": "You get a Job ID, and {first} gets the booking.",
        "how_all": "{first} says OK to each booking first. Cancel or move a booking free of charge up to 2 hours before.",
        "how_p": "Work above Rs. {limit} is booked only after {first} says OK. Cancel or move a booking free of charge up to 2 hours before.",
        "where": "Where {first} works", "where_p": "Other areas may be possible with an extra travel charge.",
        "week": "Working days", "open": "open", "shut": "holiday", "sunday": "Sunday is a holiday, except for emergencies.",
        "jobs": "Verified jobs", "jobs_p": "A job is counted only after the customer has confirmed the finished work.",
        "no_ratings": "No ratings yet", "no_ratings_p": "Customers can give 1 to 5 after they have paid. Their ratings will be shown here.",
        "ratings": "out of 5, from {n} ratings", "rating_1": "out of 5, from 1 rating", "down": "The number of jobs cannot be shown right now.",
        "qr": "Scan to open this page on another phone",
    },
    language.TANGLISH: {
        "example": "Example: Saatchi senja oru worker page", "about": "Saatchi pathi",
        "home_title": "{name}, {city} electrician", "lead": "Venum-gra velaiya ON pannunga, labour vilai paarunga, neram select pannunga.",
        "rates": "Labour vilai", "rates_p": "Labour mattum. Parts shop vilaila varum, final price nerla confirm aagum.",
        "real_title": "{name}, {areas}", "u_job": "oru velaikku", "telegram": "Telegram-la ezhudhunga",
        "u_visit": "oru visit-ku", "u_fan": "oru fan-ku", "u_point": "oru point-ku", "u_MCB": "oru MCB-ku", "u_inverter": "oru inverter-ku",
        "warranty": "30 naal labour warranty", "warranty_p": "30 naalukkulla adhe problem thirumba vandha, {first} labour kaasu illaama sari pannuvaanga.",
        "pay": "Velai mudinjadhum pay pannunga", "pay_p": "UPI, GPay, PhonePe illa cash.",
        "visit": "Mudhalla {first} paakkanum, appuram dhaan vilai", "visit_p": "Adhe naal velai senja Rs. {visit} visit charge kidaiyaadhu.",
        "w_full house rewiring": "Full house rewiring", "w_earthing": "Earthing", "w_short circuit tracing": "Short circuit tracing", "w_meter shifting": "Meter shifting",
        "how": "Booking epdi nadakkum", "h1": "Vilai", "h1_p": "Velai and ethana nu select pannunga. Motha labour vilai udane theriyum.",
        "h2": "Neram", "h2_p": "{first}-oda calendar-la free neram select pannunga.", "h3": "Address", "h3_p": "Velai enga nu sollunga, unga peyar and mobile number kudunga.",
        "h4": "Booked", "h4_p": "Ungalukku Job ID varum, {first}-ku booking poidum.",
        "how_all": "Ovvoru booking-kum mudhalla {first} OK sollanum. 2 mani neram munnadi varai free-a cancel illa maathalaam.",
        "how_p": "Rs. {limit}-ku mela irukka velai {first} OK sonna apram dhaan book aagum. 2 mani neram munnadi varai free-a cancel illa maathalaam.",
        "where": "{first} velai seira edangal", "where_p": "Vera area-ku extra travel charge-oda mudiyalaam.",
        "week": "Velai naatkal", "open": "open", "shut": "leave", "sunday": "Sunday leave, emergency-ku mattum varuvaanga.",
        "jobs": "Verified jobs", "jobs_p": "Customer velai mudinjadha confirm panna apram dhaan oru job kanakkula varum.",
        "no_ratings": "Innum rating illa", "no_ratings_p": "Customers pay panna apram 1 to 5 rating kudukkalaam. Adhu inga varum.",
        "ratings": "/ 5, {n} ratings", "rating_1": "/ 5, 1 rating", "down": "Jobs kanakku ippo kaatta mudiyala.",
        "qr": "Vera phone-la indha page open panna scan pannunga",
    },
    language.TAMIL: {
        "example": "உதாரணம்: Saatchi உருவாக்கிய பக்கம்", "about": "Saatchi பற்றி",
        "home_title": "{name}, {city} எலக்ட்ரீஷியன்", "lead": "வேண்டிய வேலையை ஆன் செய்து, கூலியைப் பார்த்து, நேரத்தைத் தேர்ந்தெடுங்கள்.",
        "rates": "கூலி விவரம்", "rates_p": "இது கூலி மட்டும். பொருட்களுக்கு கடை விலை தனி. இறுதி விலை நேரில் உறுதி செய்யப்படும்.",
        "real_title": "{name}, {areas}", "u_job": "ஒரு வேலைக்கு", "telegram": "Telegram-ல் எழுதுங்கள்",
        "u_visit": "ஒரு முறைக்கு", "u_fan": "ஒரு ஃபேனுக்கு", "u_point": "ஒரு பாயிண்டுக்கு", "u_MCB": "ஒரு MCB-க்கு", "u_inverter": "ஒரு இன்வெர்ட்டருக்கு",
        "warranty": "30 நாள் வேலை உத்தரவாதம்", "warranty_p": "30 நாட்களுக்குள் அதே பிரச்சனை வந்தால், {first} கூலி வாங்காமல் சரி செய்வார்.",
        "pay": "வேலை முடிந்ததும் பணம்", "pay_p": "UPI, GPay, PhonePe அல்லது ரொக்கம்.",
        "visit": "{first} நேரில் பார்த்த பிறகே விலை", "visit_p": "அதே நாளில் வேலையைச் செய்தால் Rs. {visit} வருகைக் கட்டணம் இல்லை.",
        "w_full house rewiring": "முழு வீட்டு ரீவயரிங்", "w_earthing": "எர்த்திங்", "w_short circuit tracing": "ஷார்ட் சர்க்யூட் கண்டறிதல்", "w_meter shifting": "மீட்டர் இடமாற்றம்",
        "how": "புக் செய்வது எப்படி", "h1": "விலை", "h1_p": "வேலையையும் எண்ணிக்கையையும் தேர்ந்தெடுங்கள். மொத்த கூலி உடனே தெரியும்.",
        "h2": "நேரம்", "h2_p": "{first} அவர்களின் காலி நேரத்தைத் தேர்ந்தெடுங்கள்.", "h3": "முகவரி", "h3_p": "வேலை நடக்கும் இடம், உங்கள் பெயர், மொபைல் எண்ணைக் கொடுங்கள்.",
        "h4": "புக் ஆனது", "h4_p": "உங்களுக்கு Job ID வரும். {first} அவர்களுக்கு புக்கிங் சென்றுவிடும்.",
        "how_all": "ஒவ்வொரு புக்கிங்கிற்கும் முதலில் {first} சரி சொல்ல வேண்டும். 2 மணி நேரத்திற்கு முன்பு வரை இலவசமாக ரத்து செய்யலாம் அல்லது மாற்றலாம்.",
        "how_p": "Rs. {limit}-க்கு மேற்பட்ட வேலை {first} சரி சொன்ன பிறகே புக் ஆகும். 2 மணி நேரத்திற்கு முன்பு வரை இலவசமாக ரத்து செய்யலாம் அல்லது மாற்றலாம்.",
        "where": "{first} வேலை செய்யும் இடங்கள்", "where_p": "மற்ற இடங்களுக்கு கூடுதல் பயணக் கட்டணத்துடன் வர முடியலாம்.",
        "week": "வேலை நாட்கள்", "open": "வேலை நாள்", "shut": "விடுமுறை", "sunday": "ஞாயிறு விடுமுறை. அவசர வேலைக்கு மட்டும் விதிவிலக்கு.",
        "jobs": "உறுதி செய்யப்பட்ட வேலைகள்", "jobs_p": "வேலை முடிந்ததை வாடிக்கையாளர் உறுதி செய்த பிறகே கணக்கில் சேரும்.",
        "no_ratings": "இன்னும் ரேட்டிங் இல்லை", "no_ratings_p": "பணம் செலுத்திய பிறகு வாடிக்கையாளர்கள் 1 முதல் 5 வரை ரேட்டிங் தரலாம். அது இங்கே வரும்.",
        "ratings": "/ 5, {n} ரேட்டிங்", "rating_1": "/ 5, 1 ரேட்டிங்", "down": "வேலைகளின் எண்ணிக்கையை இப்போது காட்ட முடியவில்லை.",
        "qr": "வேறு போனில் இந்தப் பக்கத்தைத் திறக்க ஸ்கேன் செய்யுங்கள்",
    },
    language.HINDI: {
        "example": "उदाहरण: Saatchi का बनाया एक पेज", "about": "Saatchi के बारे में",
        "home_title": "{name}, {city} में इलेक्ट्रीशियन", "lead": "जो काम चाहिए उसे ऑन कीजिए, मज़दूरी देखिए और समय चुनिए।",
        "rates": "मज़दूरी की दरें", "rates_p": "यह सिर्फ़ मज़दूरी है। सामान दुकान की कीमत पर अलग से, और अंतिम कीमत मौके पर तय होगी।",
        "real_title": "{name}, {areas}", "u_job": "हर काम", "telegram": "Telegram पर लिखिए",
        "u_visit": "हर विज़िट", "u_fan": "हर पंखा", "u_point": "हर पॉइंट", "u_MCB": "हर MCB", "u_inverter": "हर इन्वर्टर",
        "warranty": "काम पर 30 दिन की वारंटी", "warranty_p": "30 दिन में वही खराबी फिर आए, तो {first} बिना मज़दूरी के ठीक करेंगे।",
        "pay": "काम पूरा होने पर पेमेंट", "pay_p": "UPI, GPay, PhonePe या नकद।",
        "visit": "{first} पहले देखेंगे, फिर कीमत बताएँगे", "visit_p": "उसी दिन काम कराने पर Rs. {visit} का विज़िट चार्ज नहीं लगेगा।",
        "w_full house rewiring": "पूरे घर की रीवायरिंग", "w_earthing": "अर्थिंग", "w_short circuit tracing": "शॉर्ट सर्किट ढूँढना", "w_meter shifting": "मीटर शिफ़्ट करना",
        "how": "बुकिंग कैसे होती है", "h1": "कीमत", "h1_p": "काम और गिनती चुनिए। कुल मज़दूरी तुरंत दिखेगी।",
        "h2": "समय", "h2_p": "{first} के कैलेंडर से खाली समय चुनिए।", "h3": "पता", "h3_p": "काम की जगह, अपना नाम और मोबाइल नंबर दीजिए।",
        "h4": "बुक हुआ", "h4_p": "आपको Job ID मिलेगी और {first} को बुकिंग।",
        "how_all": "हर बुकिंग के लिए पहले {first} की मंज़ूरी चाहिए। 2 घंटे पहले तक बुकिंग मुफ़्त में रद्द कर या बदल सकते हैं।",
        "how_p": "Rs. {limit} से ऊपर का काम {first} की मंज़ूरी के बाद ही बुक होगा। 2 घंटे पहले तक बुकिंग मुफ़्त में रद्द कर या बदल सकते हैं।",
        "where": "{first} कहाँ काम करते हैं", "where_p": "दूसरे इलाकों में अतिरिक्त यात्रा खर्च के साथ आना संभव हो सकता है।",
        "week": "काम के दिन", "open": "काम का दिन", "shut": "छुट्टी", "sunday": "रविवार को छुट्टी, इमरजेंसी को छोड़कर।",
        "jobs": "पुष्टि किए हुए काम", "jobs_p": "ग्राहक जब पूरा हुआ काम कन्फ़र्म करता है, तभी वह गिना जाता है।",
        "no_ratings": "अभी कोई रेटिंग नहीं", "no_ratings_p": "पेमेंट के बाद ग्राहक 1 से 5 तक रेटिंग दे सकते हैं। वह यहाँ दिखेगी।",
        "ratings": "/ 5, {n} रेटिंग", "rating_1": "/ 5, 1 रेटिंग", "down": "कामों की संख्या अभी नहीं दिखाई जा सकती।",
        "qr": "दूसरे फ़ोन पर यह पेज खोलने के लिए स्कैन कीजिए",
    },
}


def _rates(worker: dict, t: dict, lang: str) -> str:
    no_price = site.TEXTS[lang]["no_price"]
    return "".join(f'<li><span>{escape(site.word(v["label"], lang))}<small>{escape(t.get("u_" + v["unit"], v["unit"]))}</small></span>'
                   f'<strong class="big">{escape(no_price) if v["price"] is None else site.price(worker, v["price"])}</strong></li>' for v in worker["rate_card"].values())


def _week(worker: dict, t: dict, lang: str) -> str:
    days = worker["working_hours"]["days"]
    return "".join(f'<li class="{"up" if d in days else "down"}"><i></i>{escape(site.day(d, lang, short=True))}'
                   f'<span class="off"> {escape(t["open" if d in days else "shut"])}</span></li>' for d in site.WEEK)


def _first_name(record: dict) -> str:
    """Not for website customers: their form says that only the worker gets the name."""
    if channels.of(str(record.get("customer_chat_id") or "")) == channels.WEB:
        return "Customer"
    return str(record.get("customer_name") or "Customer").split(" ")[0]


def _jobs(t: dict) -> str:
    """Verified jobs and ratings. The page also opens when the database does not answer: Render checks this address."""
    try:
        stats = post_job.get_profile_stats()
    except PyMongoError as e:
        print("Database error:", type(e).__name__)
        return f'<p class="count">{escape(t["down"])}</p>'
    if stats["review_count"]:
        words = t["rating_1"] if stats["review_count"] == 1 else t["ratings"].replace("{n}", str(stats["review_count"]))
        quotes = "".join(f'<li><p>{escape(str(r.get("review") or ""))}</p><small>{escape(_first_name(r))}, '
                         f'{r["rating"]}/5, {escape(str(r.get("service") or ""))}</small></li>' for r in stats["recent_reviews"])
        rating = f'<p class="stars"><strong class="big">{stats["avg_rating"]}</strong> {escape(words)}</p><ul class="quotes">{quotes}</ul>'
    else:
        rating = f'<h3>{escape(t["no_ratings"])}</h3><p>{escape(t["no_ratings_p"])}</p>'
    return (f'<div class="slip"><h2>{escape(t["jobs"])}</h2><p class="big count">{stats["verified_count"]}</p><p>{escape(t["jobs_p"])}</p></div>'
            f'<div class="rating">{rating}</div>')


def add_to(app) -> None:
    @app.get(site.WORKER, response_class=HTMLResponse)
    def worker_page(request: Request):
        lang = site.of_request(request)
        worker = workers.current()
        t = site.fill(worker, lang, TEXTS[lang])
        if not site.is_sample(worker):
            t["home_title"] = t["real_title"]
        if not worker.get("auto_approve_limit", 2000):  # no prices yet
            t["how_p"] = t["how_all"]
        needs = "".join(f'<li>{escape(t.get("w_" + w, w))}</li>' for w in worker["needs_site_visit"])
        names = "".join(f"<li>{escape(site.word(a, lang))}</li>" for a in site.areas(worker))
        html = site.render("worker", worker, lang, site.WORKER, t, rates=_rates(worker, t, lang), needs=needs, area_names=names,
                           week_days=_week(worker, t, lang), jobs_html=_jobs(t), person=escape(worker["name"]), long=" class=long" * (max(map(len, worker["name"].split())) > 8), qr_url=f"{site.page_url(worker)}/qr.png")
        return HTMLResponse(html, headers={"Cache-Control": "no-cache", "Vary": "Accept-Language"})

    @app.get("/qr.png")
    def page_qr(request: Request):
        """/<worker>/qr.png, to print or to send. It opens the worker's page."""
        host = str(request.base_url).replace("http://", "https://", 1).rstrip("/")
        picture = io.BytesIO()
        qrcode.make(host + site.page_url(workers.current())).save(picture, format="PNG")
        return Response(picture.getvalue(), media_type="image/png", headers={"Cache-Control": "public, max-age=86400"})

    @app.get("/profile")
    def old_profile(request: Request):
        """Old links and printed QR codes."""
        lang = request.query_params.get("lang")
        return RedirectResponse(f"{site.WORKER}?lang={lang}" if lang in language.ALL else site.WORKER)
