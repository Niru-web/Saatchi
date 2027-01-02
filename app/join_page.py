"""/join: a tradesperson fills in the sign-up form on the website, and connects Telegram as the last step.

join_forms: {id: hash of the code in the Telegram link, at, lang, + the answers of signup.STEPS}. Nobody is told about a form: it becomes
a sign-up only when somebody opens its link in Telegram, sees everything again and taps "send" there. So every worker has a Telegram
account that gets the alerts, and nobody can sign up somebody else's. See signup.open_form().
"""
from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from . import countries, language, letters, limits, signup, site

JOIN = "/join"
FIELDS = ("name", "trade", "country", "zone", "area", "days", "hours", "services", "upi")
_HOURS = [f"{h:02d}:{m}" for h in range(5, 24) for m in ("00", "30")]

TEXTS = {
    language.ENGLISH: {
        "country": "Country", "choose": "Choose your country", "zone": "Your local time", "name_h_x": "For example: Maria's Plumbing. Please use English letters.", "area_h_x": "The city and the parts of it. Please use English letters.", "extra_x": "Prices, days, hours, payment", "price_x": "Price in {c}", "upi_x": "How customers pay you", "upi_h_x": "A payment link, a bank account or cash. Everyone who gets an invoice sees it, so write no password or card number. Check every letter.", "e_country": "Choose the country where you work.", "e_zone": "Choose your local time.", "e_upi_x": "Use English letters, at most 150. You can also leave it empty.",
        "title": "Join Saatchi as a worker", "h1": "Join Saatchi",
        "lead": "Four answers, then connect your Telegram. Saatchi checks it, and you get your own page for your customers.",
        "public": "Customers will see your name, work, area, days, hours and prices. Saatchi's website lists you under your work, with your ratings.",
        "name": "Your name or your shop's name", "name_h": "For example: Kumar Plumbing. Tamil or Hindi letters are fine too.",
        "trade": "Your work", "trade_h": "Choose everything you do.", "other": "Other work that is not here", "other_h": "For example: Glass fitter", "extra": "Prices, days, hours, UPI ID", "extra_h": "Optional. You can also add or change these later on Telegram.", "area": "Areas where you work", "area_h": "For example: Tambaram, Chromepet",
        "days": "Working days", "hours": "Working hours", "from": "From", "to": "To",
        "services": "Your work and your labour price", "services_h": "Only labour, without parts. Change the names as you like and remove what you do not do. Leave the price empty where it varies: then Saatchi asks you each time.",
        "work": "Work", "price": "Price in Rs.", "more": "Add more work", "remove": "Remove",
        "upi": "UPI ID", "optional": "optional", "upi_h": "Like name@bank. It goes on your invoices, so customers pay you directly. Check every letter.",
        "go": "Next: connect Telegram", "wait": "One moment...",
        "last": "One more step: connect Telegram", "last_p": "Your details are not sent yet. Open Telegram and tap START. You see your details there again. If they are right, tap \"All correct, send\".",
        "why": "Your bookings and alerts come to this Telegram account. The button works for 24 hours.", "open": "Open Telegram", "back": "Change something",
        "or": "You can also answer the same questions on Telegram, by text or voice note:", "or_go": "Join on Telegram instead",
        "e_name": "Write your name, at most 40 letters.", "e_trade": "Choose your work, or write it.", "e_area": "Write the areas where you work.",
        "e_days": "Choose at least one day.", "e_hours": "The end must be at least 1 hour after the start.",
        "e_services": "Write the name of each work, and prices as whole numbers.",
        "e_upi": "This is not a UPI ID. It looks like name@bank. You can also leave it empty.",
        "failed": "That did not work. Please try again in a few minutes.", "check": "Please look at the fields marked in red.",
    },
    language.TANGLISH: {
        "country": "Naadu", "choose": "Unga naatta select pannunga", "zone": "Unga oor neram", "name_h_x": "Example: Maria's Plumbing. English letters-la ezhudhunga.", "area_h_x": "Oor and angae irukka area. English letters-la ezhudhunga.", "extra_x": "Vilai, naatkal, neram, payment", "price_x": "Vilai {c}", "upi_x": "Customers epdi pay pannuvaanga", "upi_h_x": "Payment link, bank account illa cash. Idhu invoice-la varum, so password, card number podaadheenga. Ovvoru ezhuthum check pannunga.", "e_country": "Neenga velai seira naatta select pannunga.", "e_zone": "Unga oor nerathai select pannunga.", "e_upi_x": "English letters-la 150 ezhuthu varai. Kaaliyaavum vidalaam.",
        "title": "Saatchi-la worker-aa serunga", "h1": "Saatchi-la serunga",
        "lead": "Naalu badhil, apram unga Telegram connect. Saatchi check panna apram, unga customers-ku sondha page kidaikkum.",
        "public": "Unga peyar, velai, area, naatkal, neram, vilai customers-ku theriyum. Saatchi website-la unga velai section-la, unga rating-oda ungala kaattum.",
        "name": "Unga peyar illa kadai peyar", "name_h": "Example: Kumar Plumbing. Tamil-la kooda ezhudhalaam.",
        "trade": "Unga velai", "trade_h": "Neenga seira ellathaiyum select pannunga.", "other": "Inga illaadha vera velai", "other_h": "Example: Glass fitter", "extra": "Vilai, naatkal, neram, UPI ID", "extra_h": "Kattaayam illa. Apram Telegram-la kooda podalaam, maathalaam.", "area": "Endha area-la velai seiveenga", "area_h": "Example: Tambaram, Chromepet",
        "days": "Velai naatkal", "hours": "Velai neram", "from": "Irundhu", "to": "Varai",
        "services": "Unga velai and labour vilai", "services_h": "Labour mattum, parts illaama. Peyara maathalaam, neenga seiyaadha velaiya edunga. Vilai maarum-na kaaliya vidunga: appo Saatchi ovvoru thadavaiyum ungakitta kekkum.",
        "work": "Velai", "price": "Vilai Rs.", "more": "Innoru velai serunga", "remove": "Edunga",
        "upi": "UPI ID", "optional": "venum-na", "upi_h": "name@bank maadhiri. Idhu unga invoice-la varum, customers ungalukku neradiya pay pannuvaanga. Ovvoru ezhuthum check pannunga.",
        "go": "Adutha step: Telegram connect", "wait": "Oru nimisham...",
        "last": "Innum oru step: Telegram connect pannunga", "last_p": "Unga details innum anuppala. Telegram open panni START tap pannunga. Anga unga details thirumba varum. Sariya irundha \"Ellam correct, anuppu\" tap pannunga.",
        "why": "Unga bookings and alerts indha Telegram account-ku varum. Indha button 24 mani neram velai seiyum.", "open": "Telegram open pannunga", "back": "Maathanum",
        "or": "Idhe kelvigalukku Telegram-la ezhudhi illa voice note-la badhil sollalaam:", "or_go": "Telegram-la serunga",
        "e_name": "Unga peyar podunga, 40 ezhuthu varai.", "e_trade": "Unga velaiya select pannunga, illa ezhudhunga.", "e_area": "Neenga velai seira area-va podunga.",
        "e_days": "Oru naalaavadhu select pannunga.", "e_hours": "Mudiyum neram, aarambikkum nerathukku 1 mani neramaavadhu apram irukkanum.",
        "e_services": "Ovvoru velaikkum peyar podunga, vilaiya muzhu number-aa podunga.",
        "e_upi": "Idhu UPI ID illa. name@bank maadhiri irukkum. Kaaliyaavum vidalaam.",
        "failed": "Adhu velai seiyala. Konja neram kazhichu thirumba try pannunga.", "check": "Sivappu-la irukkaradha paarunga.",
    },
    language.TAMIL: {
        "country": "நாடு", "choose": "உங்கள் நாட்டைத் தேர்ந்தெடுங்கள்", "zone": "உங்கள் ஊர் நேரம்", "name_h_x": "உதாரணம்: Maria's Plumbing. ஆங்கில எழுத்தில் எழுதுங்கள்.", "area_h_x": "நகரமும் அதில் உள்ள பகுதிகளும். ஆங்கில எழுத்தில் எழுதுங்கள்.", "extra_x": "விலை, நாட்கள், நேரம், பணம்", "price_x": "விலை {c}", "upi_x": "வாடிக்கையாளர்கள் எப்படிப் பணம் தருவார்கள்", "upi_h_x": "Payment link, வங்கிக் கணக்கு அல்லது ரொக்கம். இது இன்வாய்ஸில் வரும், எனவே கடவுச்சொல், கார்டு எண் எழுதாதீர்கள். ஒவ்வொரு எழுத்தையும் சரிபாருங்கள்.", "e_country": "நீங்கள் வேலை செய்யும் நாட்டைத் தேர்ந்தெடுங்கள்.", "e_zone": "உங்கள் ஊர் நேரத்தைத் தேர்ந்தெடுங்கள்.", "e_upi_x": "ஆங்கில எழுத்தில் 150 எழுத்து வரை. காலியாகவும் விடலாம்.",
        "title": "Saatchi-யில் வேலையாளாகச் சேருங்கள்", "h1": "Saatchi-யில் சேருங்கள்",
        "lead": "நான்கு பதில்கள், பிறகு உங்கள் Telegram-ஐ இணையுங்கள். Saatchi சரிபார்த்த பிறகு, உங்கள் வாடிக்கையாளர்களுக்கான சொந்தப் பக்கம் கிடைக்கும்.",
        "public": "உங்கள் பெயர், வேலை, பகுதி, நாட்கள், நேரம், விலை வாடிக்கையாளர்களுக்குத் தெரியும். Saatchi இணையதளம் உங்கள் வேலையின் பிரிவில், உங்கள் ரேட்டிங்குடன் உங்களைக் காட்டும்.",
        "name": "உங்கள் பெயர் அல்லது கடையின் பெயர்", "name_h": "உதாரணம்: குமார். தமிழிலும் எழுதலாம்.",
        "trade": "உங்கள் வேலை", "trade_h": "நீங்கள் செய்யும் எல்லாவற்றையும் தேர்ந்தெடுங்கள்.", "other": "இங்கே இல்லாத வேறு வேலை", "other_h": "உதாரணம்: Glass fitter", "extra": "விலை, நாட்கள், நேரம், UPI ID", "extra_h": "கட்டாயம் இல்லை. பிறகு Telegram-லும் சேர்க்கலாம், மாற்றலாம்.", "area": "வேலை செய்யும் பகுதிகள்", "area_h": "உதாரணம்: தாம்பரம், அடையாறு",
        "days": "வேலை நாட்கள்", "hours": "வேலை நேரம்", "from": "முதல்", "to": "வரை",
        "services": "உங்கள் வேலைகளும் கூலியும்", "services_h": "கூலி மட்டும், பொருட்கள் இல்லாமல். பெயரை மாற்றலாம், நீங்கள் செய்யாததை நீக்குங்கள். விலை மாறுமென்றால் காலியாக விடுங்கள்: ஒவ்வொரு முறையும் Saatchi உங்களிடம் கேட்கும்.",
        "work": "வேலை", "price": "விலை Rs.", "more": "இன்னொரு வேலை சேர்க்க", "remove": "நீக்கு",
        "upi": "UPI ID", "optional": "விருப்பம்", "upi_h": "name@bank போல. இது உங்கள் இன்வாய்ஸில் வரும், வாடிக்கையாளர்கள் நேரடியாக உங்களுக்குப் பணம் அனுப்புவார்கள். ஒவ்வொரு எழுத்தையும் சரிபாருங்கள்.",
        "go": "அடுத்து: Telegram இணைக்க", "wait": "ஒரு நிமிடம்...",
        "last": "இன்னும் ஒரு படி: Telegram-ஐ இணையுங்கள்", "last_p": "உங்கள் விவரங்கள் இன்னும் அனுப்பப்படவில்லை. Telegram-ஐத் திறந்து START தட்டுங்கள். அங்கே உங்கள் விவரங்கள் மீண்டும் வரும். சரியாக இருந்தால் \"எல்லாம் சரி, அனுப்பு\" தட்டுங்கள்.",
        "why": "உங்கள் புக்கிங்கும் தகவல்களும் இந்த Telegram கணக்கிற்கு வரும். இந்தப் பட்டன் 24 மணி நேரம் வேலை செய்யும்.", "open": "Telegram திறக்க", "back": "மாற்ற வேண்டும்",
        "or": "இதே கேள்விகளுக்கு Telegram-ல் எழுதியோ வாய்ஸ் நோட்டிலோ பதில் சொல்லலாம்:", "or_go": "Telegram-ல் சேருங்கள்",
        "e_name": "உங்கள் பெயரை எழுதுங்கள், 40 எழுத்து வரை.", "e_trade": "உங்கள் வேலையைத் தேர்ந்தெடுங்கள், அல்லது எழுதுங்கள்.", "e_area": "வேலை செய்யும் பகுதிகளை எழுதுங்கள்.",
        "e_days": "ஒரு நாளையாவது தேர்ந்தெடுங்கள்.", "e_hours": "முடியும் நேரம், தொடங்கும் நேரத்துக்கு 1 மணி நேரமாவது பிறகு இருக்க வேண்டும்.",
        "e_services": "ஒவ்வொரு வேலையின் பெயரையும் எழுதுங்கள், விலையை முழு எண்ணாக எழுதுங்கள்.",
        "e_upi": "இது UPI ID இல்லை. name@bank போல இருக்கும். காலியாகவும் விடலாம்.",
        "failed": "அது வேலை செய்யவில்லை. சில நிமிடங்கள் கழித்து மீண்டும் முயற்சி செய்யுங்கள்.", "check": "சிவப்பில் உள்ளதைப் பாருங்கள்.",
    },
    language.HINDI: {
        "country": "देश", "choose": "अपना देश चुनिए", "zone": "आपका स्थानीय समय", "name_h_x": "जैसे: Maria's Plumbing। अंग्रेज़ी अक्षरों में लिखिए।", "area_h_x": "शहर और उसके इलाके। अंग्रेज़ी अक्षरों में लिखिए।", "extra_x": "कीमत, दिन, समय, पेमेंट", "price_x": "कीमत {c}", "upi_x": "ग्राहक आपको पैसे कैसे देंगे", "upi_h_x": "Payment link, बैंक खाता या नकद। यह इनवॉइस पर दिखेगा, इसलिए पासवर्ड या कार्ड नंबर न लिखें। हर अक्षर जाँच लीजिए।", "e_country": "जिस देश में काम करते हैं, वह चुनिए।", "e_zone": "अपना स्थानीय समय चुनिए।", "e_upi_x": "अंग्रेज़ी अक्षरों में, ज़्यादा से ज़्यादा 150। खाली भी छोड़ सकते हैं।",
        "title": "Saatchi से कारीगर के रूप में जुड़िए", "h1": "Saatchi से जुड़िए",
        "lead": "चार जवाब, फिर अपना Telegram जोड़िए। Saatchi की जाँच के बाद आपको ग्राहकों के लिए अपना पेज मिलेगा।",
        "public": "आपका नाम, काम, इलाका, दिन, समय और कीमत ग्राहकों को दिखेगी। Saatchi की वेबसाइट आपको आपके काम के सेक्शन में, आपकी रेटिंग के साथ दिखाएगी।",
        "name": "आपका नाम या दुकान का नाम", "name_h": "जैसे: कुमार। हिन्दी में भी लिख सकते हैं।",
        "trade": "आपका काम", "trade_h": "जो भी काम करते हैं, सब चुनिए।", "other": "कोई और काम जो यहाँ नहीं है", "other_h": "जैसे: Glass fitter", "extra": "कीमत, दिन, समय, UPI ID", "extra_h": "ज़रूरी नहीं। बाद में Telegram पर भी डाल या बदल सकते हैं।", "area": "किन इलाकों में काम करते हैं", "area_h": "जैसे: दिल्ली, नोएडा",
        "days": "काम के दिन", "hours": "काम का समय", "from": "से", "to": "तक",
        "services": "आपके काम और मज़दूरी", "services_h": "सिर्फ़ मज़दूरी, सामान के बिना। नाम बदल सकते हैं, जो काम नहीं करते उसे हटाइए। कीमत बदलती रहती है तो खाली छोड़िए: Saatchi हर बार आपसे पूछेगा।",
        "work": "काम", "price": "कीमत Rs.", "more": "एक और काम जोड़िए", "remove": "हटाइए",
        "upi": "UPI ID", "optional": "ज़रूरी नहीं", "upi_h": "जैसे name@bank। यह आपके इनवॉइस पर आएगी और ग्राहक सीधे आपको पैसे देंगे। हर अक्षर जाँच लीजिए।",
        "go": "आगे: Telegram जोड़िए", "wait": "एक मिनट...",
        "last": "एक कदम और: Telegram जोड़िए", "last_p": "आपकी जानकारी अभी भेजी नहीं गई है। Telegram खोलकर START दबाइए। वहाँ आपकी जानकारी फिर दिखेगी। सही हो तो \"सब सही है, भेजिए\" दबाइए।",
        "why": "बुकिंग और सूचनाएँ इसी Telegram अकाउंट पर आएँगी। यह बटन 24 घंटे काम करता है।", "open": "Telegram खोलिए", "back": "कुछ बदलना है",
        "or": "इन्हीं सवालों के जवाब Telegram पर लिखकर या वॉइस नोट से भी दे सकते हैं:", "or_go": "Telegram पर जुड़िए",
        "e_name": "अपना नाम लिखिए, ज़्यादा से ज़्यादा 40 अक्षर।", "e_trade": "अपना काम चुनिए, या लिखिए।", "e_area": "जिन इलाकों में काम करते हैं, वे लिखिए।",
        "e_days": "कम से कम एक दिन चुनिए।", "e_hours": "खत्म होने का समय शुरू होने से कम से कम 1 घंटा बाद होना चाहिए।",
        "e_services": "हर काम का नाम लिखिए, और कीमत पूरी संख्या में लिखिए।",
        "e_upi": "यह UPI ID नहीं है। यह name@bank जैसी होती है। खाली भी छोड़ सकते हैं।",
        "failed": "यह नहीं हुआ। कुछ मिनट बाद फिर कोशिश कीजिए।", "check": "लाल रंग वाली जगह देखिए।",
    },
}


class _Service(BaseModel):
    label: str = Field(max_length=200)
    price: int | None = None


class _Form(BaseModel):
    lang: str = language.ENGLISH
    country: str = Field(countries.INDIA, max_length=2)  # a page opened before this was asked sends none
    zone: str = Field("", max_length=40)
    name: str = Field("", max_length=200)
    trade: list[str] | str = Field([], max_length=40)  # a page opened before several were possible sends one text
    other: str = Field("", max_length=200)  # a trade that is not in the list
    area: str = Field("", max_length=400)
    days: list[str] = Field([], max_length=7)
    hours: list[str] = Field([], max_length=2)
    services: list[_Service] = Field([], max_length=40)
    upi: str = Field("", max_length=150)


def answers(form: _Form) -> tuple[dict, list[str]]:
    """(the answers as a sign-up keeps them, the fields that are missing or wrong). The same checks as on Telegram.
    Tamil and Hindi letters become English ones here. The worker sees the result in Telegram, and can change it there."""
    picked = [form.trade] if isinstance(form.trade, str) else form.trade
    other = signup.other_trade(letters.latin(form.other))
    trades = signup._in_order([name for name in picked if name in signup.TRADES] + [other] * bool(other))
    if form.other.strip() and not other:
        trades = []
    services = [{"label": letters.latin(s.label), "price": s.price} for s in form.services]
    usual = {name for work in signup.TRADES.values() for name in work}
    if other in trades and other not in signup.TRADES and services and all(s["label"] in usual for s in services):
        services = [*services, {"label": other, "price": None}][-signup.MAX_SERVICES:]  # the page has no examples for this one
    country = form.country if form.country in countries.ALL else None
    clocks = countries.zones(country) if country else []
    place = country or countries.INDIA
    found = {
        "country": country, "zone": "" if not country else countries.zone_of(country, form.zone) or (clocks[0] if len(clocks) == 1 else None),
        "name": signup.understand("name", letters.latin(form.name)), "trade": trades or None,
        "area": signup.understand("area", letters.latin(form.area)), "days": [d for d in signup.WEEK if d in (form.days or signup.USUAL["days"])] or None,
        "hours": signup.checked_hours(form.hours) if len(form.hours) == 2 else None if form.hours else signup.USUAL["hours"],
        "services": signup.checked_services(services, place) if services else signup.usual_services(trades),
        "upi": signup.understand("upi", form.upi, place) if form.upi.strip() and country else "",
    }
    return found, [f for f in FIELDS if found[f] is None]


def _places() -> dict:
    """{country: [name, currency, how it is written, all its time zones, one for each different clock]}, for join.js"""
    return {code: [name, countries.currency(code), countries.marks(code), zones, countries.zones(code)] for code, (name, _, zones) in sorted(countries.ALL.items(), key=lambda c: c[1][0])}


def add_to(app, worker: dict, own_page) -> None:
    """worker: the sample, for the header. own_page: refuses what other websites send, see web.py"""
    per_address, everybody = limits.Window(20, 3600), limits.Window(200, 3600)

    @app.get(JOIN, response_class=HTMLResponse)
    def join_page(request: Request):
        lang = site.of_request(request)
        t = TEXTS[lang]
        days = "".join(f'<label><input type="checkbox" name="days" value="{d}"{" checked" * (d != "Sun")}><span>{site.day(d, lang)}</span></label>' for d in signup.WEEK)
        trades = "".join(f'<label><input type="checkbox" name="trade" value="{name}"><span>{site.word(name, lang)}</span></label>' for name in signup.TRADES)
        start, end = ("".join(f'<option value="{h}"{" selected" * (h == usual)}>{language.clock(h)}</option>' for h in _HOURS) for usual in ("09:00", "18:00"))
        data = {"examples": signup.TRADES, "max": signup.MAX_SERVICES, "lang": lang, "places": _places(), "old_zones": countries.OLD_ZONES,
                "t": {k: t[k] for k in t if k.startswith("e_") or k.endswith("_x") or k + "_x" in t or k in (
            "choose", "work", "remove", "failed", "check", "wait", "go")}}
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
