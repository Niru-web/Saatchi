"""/join: a tradesperson fills in the sign-up form on the website, and connects Telegram as the last step.

join_forms: {id: hash of the code in the Telegram link, at, lang, + the answers of signup.STEPS}. Nobody is told about a form: it becomes
a sign-up only when somebody opens its link in Telegram, sees everything again and taps "send" there. So every worker has a Telegram
account that gets the alerts, and nobody can sign up somebody else's. See signup.open_form().
"""
from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from . import language, limits, signup, site

JOIN = "/join"
FIELDS = ("name", "trade", "area", "days", "hours", "services", "upi")
_HOURS = [f"{h:02d}:{m}" for h in range(5, 24) for m in ("00", "30")]

TEXTS = {
    language.ENGLISH: {
        "title": "Join Saatchi as a worker", "h1": "Join Saatchi",
        "lead": "Fill in this form, then connect your Telegram. Saatchi checks your details, and after that you get your own page for your customers.",
        "public": "Customers will see your name, work, area, days, hours and prices. Saatchi's website lists you under your work, with your ratings.",
        "name": "Your name or your shop's name", "name_h": "In English letters, for example: Kumar Plumbing",
        "trade": "Your work", "area": "Areas where you work", "area_h": "In English letters, for example: Tambaram, Chromepet",
        "days": "Working days", "hours": "Working hours", "from": "From", "to": "To",
        "services": "Your work and your labour price", "services_h": "Only labour, without parts. The names are examples: change them, or leave the price empty for work you do not do.",
        "work": "Work", "price": "Price in Rs.", "more": "Add more work", "remove": "Remove",
        "upi": "UPI ID", "optional": "optional", "upi_h": "Like name@bank. It goes on your invoices, so customers pay you directly. Check every letter.",
        "go": "Next: connect Telegram", "wait": "One moment...",
        "last": "One more step: connect Telegram", "last_p": "Your details are not sent yet. Open Telegram and tap START. You see your details there again. If they are right, tap \"All correct, send\".",
        "why": "Your bookings and alerts come to this Telegram account. The button works for 24 hours.", "open": "Open Telegram", "back": "Change something",
        "or": "You can also answer the same questions on Telegram, by text or voice note:", "or_go": "Join on Telegram instead",
        "e_name": "Write your name in English letters, at most 40.", "e_trade": "Choose your work.", "e_area": "Write your areas in English letters.",
        "e_days": "Choose at least one day.", "e_hours": "The end must be at least 1 hour after the start.",
        "e_services": "Write at least one work with its price. Names in English letters, prices in whole rupees.",
        "e_upi": "This is not a UPI ID. It looks like name@bank. You can also leave it empty.",
        "failed": "That did not work. Please try again in a few minutes.", "check": "Please look at the fields marked in red.",
    },
    language.TANGLISH: {
        "title": "Saatchi-la worker-aa serunga", "h1": "Saatchi-la serunga",
        "lead": "Indha form-a fill pannunga, apram unga Telegram-a connect pannunga. Saatchi check panna apram, unga customers-ku sondha page kidaikkum.",
        "public": "Unga peyar, velai, area, naatkal, neram, vilai customers-ku theriyum. Saatchi website-la unga velai section-la, unga rating-oda ungala kaattum.",
        "name": "Unga peyar illa kadai peyar", "name_h": "English ezhuthula, example: Kumar Plumbing",
        "trade": "Unga velai", "area": "Endha area-la velai seiveenga", "area_h": "English ezhuthula, example: Tambaram, Chromepet",
        "days": "Velai naatkal", "hours": "Velai neram", "from": "Irundhu", "to": "Varai",
        "services": "Unga velai and labour vilai", "services_h": "Labour mattum, parts illaama. Peyar ellam example dhaan: maathunga, illa neenga seiyaadha velaikku vilaiya kaaliya vidunga.",
        "work": "Velai", "price": "Vilai Rs.", "more": "Innoru velai serunga", "remove": "Edunga",
        "upi": "UPI ID", "optional": "venum-na", "upi_h": "name@bank maadhiri. Idhu unga invoice-la varum, customers ungalukku neradiya pay pannuvaanga. Ovvoru ezhuthum check pannunga.",
        "go": "Adutha step: Telegram connect", "wait": "Oru nimisham...",
        "last": "Innum oru step: Telegram connect pannunga", "last_p": "Unga details innum anuppala. Telegram open panni START tap pannunga. Anga unga details thirumba varum. Sariya irundha \"Ellam correct, anuppu\" tap pannunga.",
        "why": "Unga bookings and alerts indha Telegram account-ku varum. Indha button 24 mani neram velai seiyum.", "open": "Telegram open pannunga", "back": "Maathanum",
        "or": "Idhe kelvigalukku Telegram-la ezhudhi illa voice note-la badhil sollalaam:", "or_go": "Telegram-la serunga",
        "e_name": "Peyara English ezhuthula podunga, 40 ezhuthu varai.", "e_trade": "Unga velaiya select pannunga.", "e_area": "Area-va English ezhuthula podunga.",
        "e_days": "Oru naalaavadhu select pannunga.", "e_hours": "Mudiyum neram, aarambikkum nerathukku 1 mani neramaavadhu apram irukkanum.",
        "e_services": "Oru velaiyaavadhu vilaiyoda podunga. Peyar English ezhuthula, vilai muzhu rubaa-la.",
        "e_upi": "Idhu UPI ID illa. name@bank maadhiri irukkum. Kaaliyaavum vidalaam.",
        "failed": "Adhu velai seiyala. Konja neram kazhichu thirumba try pannunga.", "check": "Sivappu-la irukkaradha paarunga.",
    },
    language.TAMIL: {
        "title": "Saatchi-யில் வேலையாளாகச் சேருங்கள்", "h1": "Saatchi-யில் சேருங்கள்",
        "lead": "இந்தப் படிவத்தை நிரப்புங்கள், பிறகு உங்கள் Telegram-ஐ இணையுங்கள். Saatchi சரிபார்த்த பிறகு, உங்கள் வாடிக்கையாளர்களுக்கான சொந்தப் பக்கம் கிடைக்கும்.",
        "public": "உங்கள் பெயர், வேலை, பகுதி, நாட்கள், நேரம், விலை வாடிக்கையாளர்களுக்குத் தெரியும். Saatchi இணையதளம் உங்கள் வேலையின் பிரிவில், உங்கள் ரேட்டிங்குடன் உங்களைக் காட்டும்.",
        "name": "உங்கள் பெயர் அல்லது கடையின் பெயர்", "name_h": "ஆங்கில எழுத்தில், உதாரணம்: Kumar Plumbing",
        "trade": "உங்கள் வேலை", "area": "வேலை செய்யும் பகுதிகள்", "area_h": "ஆங்கில எழுத்தில், உதாரணம்: Tambaram, Chromepet",
        "days": "வேலை நாட்கள்", "hours": "வேலை நேரம்", "from": "முதல்", "to": "வரை",
        "services": "உங்கள் வேலைகளும் கூலியும்", "services_h": "கூலி மட்டும், பொருட்கள் இல்லாமல். பெயர்கள் உதாரணம் மட்டுமே: ஆங்கில எழுத்தில் மாற்றலாம், நீங்கள் செய்யாத வேலைக்கு விலையைக் காலியாக விடுங்கள்.",
        "work": "வேலை", "price": "விலை Rs.", "more": "இன்னொரு வேலை சேர்க்க", "remove": "நீக்கு",
        "upi": "UPI ID", "optional": "விருப்பம்", "upi_h": "name@bank போல. இது உங்கள் இன்வாய்ஸில் வரும், வாடிக்கையாளர்கள் நேரடியாக உங்களுக்குப் பணம் அனுப்புவார்கள். ஒவ்வொரு எழுத்தையும் சரிபாருங்கள்.",
        "go": "அடுத்து: Telegram இணைக்க", "wait": "ஒரு நிமிடம்...",
        "last": "இன்னும் ஒரு படி: Telegram-ஐ இணையுங்கள்", "last_p": "உங்கள் விவரங்கள் இன்னும் அனுப்பப்படவில்லை. Telegram-ஐத் திறந்து START தட்டுங்கள். அங்கே உங்கள் விவரங்கள் மீண்டும் வரும். சரியாக இருந்தால் \"எல்லாம் சரி, அனுப்பு\" தட்டுங்கள்.",
        "why": "உங்கள் புக்கிங்கும் தகவல்களும் இந்த Telegram கணக்கிற்கு வரும். இந்தப் பட்டன் 24 மணி நேரம் வேலை செய்யும்.", "open": "Telegram திறக்க", "back": "மாற்ற வேண்டும்",
        "or": "இதே கேள்விகளுக்கு Telegram-ல் எழுதியோ வாய்ஸ் நோட்டிலோ பதில் சொல்லலாம்:", "or_go": "Telegram-ல் சேருங்கள்",
        "e_name": "பெயரை ஆங்கில எழுத்தில் எழுதுங்கள், 40 எழுத்து வரை.", "e_trade": "உங்கள் வேலையைத் தேர்ந்தெடுங்கள்.", "e_area": "பகுதிகளை ஆங்கில எழுத்தில் எழுதுங்கள்.",
        "e_days": "ஒரு நாளையாவது தேர்ந்தெடுங்கள்.", "e_hours": "முடியும் நேரம், தொடங்கும் நேரத்துக்கு 1 மணி நேரமாவது பிறகு இருக்க வேண்டும்.",
        "e_services": "ஒரு வேலையையாவது விலையுடன் எழுதுங்கள். பெயர் ஆங்கில எழுத்தில், விலை முழு ரூபாயில்.",
        "e_upi": "இது UPI ID இல்லை. name@bank போல இருக்கும். காலியாகவும் விடலாம்.",
        "failed": "அது வேலை செய்யவில்லை. சில நிமிடங்கள் கழித்து மீண்டும் முயற்சி செய்யுங்கள்.", "check": "சிவப்பில் உள்ளதைப் பாருங்கள்.",
    },
    language.HINDI: {
        "title": "Saatchi से कारीगर के रूप में जुड़िए", "h1": "Saatchi से जुड़िए",
        "lead": "यह फ़ॉर्म भरिए, फिर अपना Telegram जोड़िए। Saatchi की जाँच के बाद आपको ग्राहकों के लिए अपना पेज मिलेगा।",
        "public": "आपका नाम, काम, इलाका, दिन, समय और कीमत ग्राहकों को दिखेगी। Saatchi की वेबसाइट आपको आपके काम के सेक्शन में, आपकी रेटिंग के साथ दिखाएगी।",
        "name": "आपका नाम या दुकान का नाम", "name_h": "अंग्रेज़ी अक्षरों में, जैसे: Kumar Plumbing",
        "trade": "आपका काम", "area": "किन इलाकों में काम करते हैं", "area_h": "अंग्रेज़ी अक्षरों में, जैसे: Tambaram, Chromepet",
        "days": "काम के दिन", "hours": "काम का समय", "from": "से", "to": "तक",
        "services": "आपके काम और मज़दूरी", "services_h": "सिर्फ़ मज़दूरी, सामान के बिना। नाम सिर्फ़ उदाहरण हैं: अंग्रेज़ी अक्षरों में बदल सकते हैं। जो काम नहीं करते, उसकी कीमत खाली छोड़िए।",
        "work": "काम", "price": "कीमत Rs.", "more": "एक और काम जोड़िए", "remove": "हटाइए",
        "upi": "UPI ID", "optional": "ज़रूरी नहीं", "upi_h": "जैसे name@bank। यह आपके इनवॉइस पर आएगी और ग्राहक सीधे आपको पैसे देंगे। हर अक्षर जाँच लीजिए।",
        "go": "आगे: Telegram जोड़िए", "wait": "एक मिनट...",
        "last": "एक कदम और: Telegram जोड़िए", "last_p": "आपकी जानकारी अभी भेजी नहीं गई है। Telegram खोलकर START दबाइए। वहाँ आपकी जानकारी फिर दिखेगी। सही हो तो \"सब सही है, भेजिए\" दबाइए।",
        "why": "बुकिंग और सूचनाएँ इसी Telegram अकाउंट पर आएँगी। यह बटन 24 घंटे काम करता है।", "open": "Telegram खोलिए", "back": "कुछ बदलना है",
        "or": "इन्हीं सवालों के जवाब Telegram पर लिखकर या वॉइस नोट से भी दे सकते हैं:", "or_go": "Telegram पर जुड़िए",
        "e_name": "नाम अंग्रेज़ी अक्षरों में लिखिए, ज़्यादा से ज़्यादा 40।", "e_trade": "अपना काम चुनिए।", "e_area": "इलाके अंग्रेज़ी अक्षरों में लिखिए।",
        "e_days": "कम से कम एक दिन चुनिए।", "e_hours": "खत्म होने का समय शुरू होने से कम से कम 1 घंटा बाद होना चाहिए।",
        "e_services": "कम से कम एक काम कीमत के साथ लिखिए। नाम अंग्रेज़ी अक्षरों में, कीमत पूरे रुपये में।",
        "e_upi": "यह UPI ID नहीं है। यह name@bank जैसी होती है। खाली भी छोड़ सकते हैं।",
        "failed": "यह नहीं हुआ। कुछ मिनट बाद फिर कोशिश कीजिए।", "check": "लाल रंग वाली जगह देखिए।",
    },
}


class _Service(BaseModel):
    label: str = Field(max_length=200)
    price: int | None = None


class _Form(BaseModel):
    lang: str = language.ENGLISH
    name: str = Field("", max_length=200)
    trade: str = Field("", max_length=40)
    area: str = Field("", max_length=400)
    days: list[str] = Field([], max_length=7)
    hours: list[str] = Field([], max_length=2)
    services: list[_Service] = Field([], max_length=40)
    upi: str = Field("", max_length=100)


def answers(form: _Form) -> tuple[dict, list[str]]:
    """(the answers as a sign-up keeps them, the fields that are missing or wrong). The same checks as on Telegram."""
    found = {
        "name": signup.understand("name", form.name), "trade": form.trade if form.trade in signup.TRADES else None,
        "area": signup.understand("area", form.area), "days": [d for d in signup.WEEK if d in form.days] or None,
        "hours": signup.checked_hours(form.hours) if len(form.hours) == 2 else None,
        "services": signup.checked_services([s.model_dump() for s in form.services]),
        "upi": signup.understand("upi", form.upi) if form.upi.strip() else "",
    }
    return found, [f for f in FIELDS if found[f] is None]


def add_to(app, worker: dict, own_page) -> None:
    """worker: the sample, for the header. own_page: refuses what other websites send, see web.py"""
    per_address, everybody = limits.Window(20, 3600), limits.Window(200, 3600)

    @app.get(JOIN, response_class=HTMLResponse)
    def join_page(request: Request):
        lang = site.of_request(request)
        t = TEXTS[lang]
        days = "".join(f'<label><input type="checkbox" name="days" value="{d}"{" checked" * (d != "Sun")}><span>{site.day(d, lang)}</span></label>' for d in signup.WEEK)
        trades = "".join(f'<label><input type="radio" name="trade" value="{name}"><span>{site.word(name, lang)}</span></label>' for name in signup.TRADES)
        start, end = ("".join(f'<option value="{h}"{" selected" * (h == usual)}>{language.clock(h)}</option>' for h in _HOURS) for usual in ("09:00", "18:00"))
        data = {"examples": signup.TRADES, "max": signup.MAX_SERVICES, "lang": lang, "t": {k: t[k] for k in t if k.startswith("e_") or k in (
            "work", "price", "remove", "failed", "check", "wait", "go")}}
        return HTMLResponse(site.render("join", worker, lang, JOIN, t, day_boxes=days, trade_boxes=trades, start=start, end=end, data=site.json_data(data)),
                            headers={"Cache-Control": "no-cache", "Vary": "Accept-Language"})

    @app.post(JOIN)
    def save(form: _Form, request: Request):
        own_page(request)
        lang = form.lang if form.lang in language.ALL else language.ENGLISH
        found, wrong = answers(form)
        if wrong:
            return {"wrong": wrong}
        if not per_address.take(request.headers.get("cf-connecting-ip") or (request.client.host if request.client else "")) or not everybody.take():
            raise HTTPException(429, TEXTS[lang]["failed"])
        return {"link": f"{site.BOT}?start={signup.FORM}{signup.keep_form({**found, 'lang': lang})}"}
