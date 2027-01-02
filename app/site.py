"""What the website pages share: the texts in four languages, header, footer and the files in pages/."""
import hashlib
import json
import re
from html import escape
from pathlib import Path

from fastapi import HTTPException, Request
from fastapi.responses import Response

from . import countries, language, workers

PAGES = Path(__file__).parent / "pages"
HOME, CHAT, WORKER = "/", "/chat", "/ravi"
BOT = "https://t.me/niru_saatchi_bot"
ADDRESS = "https://saatchi.onrender.com"  # in messages
_TYPES = {".js": "text/javascript", ".css": "text/css", ".woff2": "font/woff2", ".webp": "image/webp"}
FILES = {p.relative_to(PAGES).as_posix(): p for p in PAGES.rglob("*") if p.suffix in _TYPES}  # nothing else can be asked for

CODES = {language.ENGLISH: "en", language.TAMIL: "ta", language.TANGLISH: "ta-Latn", language.HINDI: "hi"}
NAMES = {language.ENGLISH: "English", language.TAMIL: "தமிழ்", language.TANGLISH: "Tanglish", language.HINDI: "हिन्दी"}
_DAYS = {
    language.ENGLISH: ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
    language.TAMIL: ["திங்கள்", "செவ்வாய்", "புதன்", "வியாழன்", "வெள்ளி", "சனி", "ஞாயிறு"],
    language.HINDI: ["सोम", "मंगल", "बुध", "गुरु", "शुक्र", "शनि", "रवि"],
}
WEEK = _DAYS[language.ENGLISH]
_SHORT = {language.TAMIL: ["தி", "செ", "பு", "வி", "வெ", "ச", "ஞா"]}  # seven side by side on a phone

# Translations of what stands in data/worker.json. Something new there is shown as it is written
_WORDS = {
    language.TAMIL: {
        "Electrician": "எலக்ட்ரீஷியன்",
        "Velachery": "வேளச்சேரி", "Adyar": "அடையாறு", "Guindy": "கிண்டி", "Tambaram": "தாம்பரம்", "Chennai": "சென்னை",
        "Inspection / visit charge": "நேரில் வந்து பார்த்தல்", "Ceiling fan installation": "சீலிங் ஃபேன் பொருத்துதல்",
        "Fan repair (labour only)": "ஃபேன் ரிப்பேர்", "Switch or socket replacement": "ஸ்விட்ச், சாக்கெட் மாற்றுதல்",
        "Light or tube light fitting": "லைட், டியூப் லைட் பொருத்துதல்", "MCB replacement (labour only)": "MCB மாற்றுதல்",
        "Inverter installation": "இன்வெர்ட்டர் பொருத்துதல்", "New wiring point": "புதிய வயரிங் பாயிண்ட்",
    },
    language.HINDI: {
        "Electrician": "इलेक्ट्रीशियन",
        "Velachery": "वेलाचेरी", "Adyar": "अड्यार", "Guindy": "गिंडी", "Tambaram": "तांबरम", "Chennai": "चेन्नई",
        "Inspection / visit charge": "घर आकर जाँच", "Ceiling fan installation": "सीलिंग फैन लगाना",
        "Fan repair (labour only)": "पंखे की मरम्मत", "Switch or socket replacement": "स्विच, सॉकेट बदलना",
        "Light or tube light fitting": "लाइट, ट्यूब लाइट लगाना", "MCB replacement (labour only)": "MCB बदलना",
        "Inverter installation": "इन्वर्टर लगाना", "New wiring point": "नया वायरिंग पॉइंट",
    },
    language.ENGLISH: {"Inspection / visit charge": "Inspection visit", "Fan repair (labour only)": "Fan repair",
                       "MCB replacement (labour only)": "MCB replacement"},
}
_WORDS[language.TAMIL].update({"Plumber": "பிளம்பர்", "Painter": "பெயிண்டர்", "Carpenter": "தச்சர்", "AC technician": "AC டெக்னீஷியன்"})
_WORDS[language.HINDI].update({"Plumber": "प्लंबर", "Painter": "पेंटर", "Carpenter": "बढ़ई", "AC technician": "AC टेक्नीशियन"})
_WORDS[language.TAMIL].update({"Mason": "கொத்தனார்", "Tile worker": "டைல்ஸ் வேலை", "Welder": "வெல்டர்", "Appliance repair": "வீட்டு சாதன ரிப்பேர்", "Cleaner": "சுத்தம் செய்பவர்"})
_WORDS[language.HINDI].update({"Mason": "राजमिस्त्री", "Tile worker": "टाइल मिस्त्री", "Welder": "वेल्डर", "Appliance repair": "घरेलू मशीन रिपेयर", "Cleaner": "सफ़ाई कर्मचारी"})
_WORDS[language.TANGLISH] = _WORDS[language.ENGLISH]


def word(text: str, lang: str) -> str:
    return _WORDS[lang].get(text, text)


def day(name: str, lang: str, short: bool = False) -> str:
    return (short and _SHORT.get(lang) or _DAYS.get(lang, WEEK))[WEEK.index(name)]


# {name}, {first} (name), {areas}, {hours} and {limit} come from data/worker.json
TEXTS = {
    language.ENGLISH: {
        "languages": "Language", "cta": "Chat and book", "footer_safe": "Sparks or a burning smell? Switch off the main switch first and stay away from the board.",
        "footer_ai": "Replies in the chat are written by {first}'s AI assistant, Saatchi.", "hours": "{days}, {open} to {close}",
        "title": "Saatchi demo: price and booking",
        "no_price": "Ask for the price", "no_price_h": "{first} has no fixed price for this. Choose a time and send it: {first} answers in this chat. Nothing is booked before that.",
        "panel": "Price and booking", "service": "Choose the work you need", "quantity": "How many?", "total": "Rs. {n}", "total_h": "Total labour",
        "parts": "Parts are extra. Final price confirmed on site.", "choose": "Choose a time", "day": "Day", "time": "Time",
        "none": "No free time on this day. Please choose another day.", "address": "Address where the work is", "book": "Book this visit",
        "pick": "Please choose a time.", "name": "Your name", "phone": "Mobile number (from another country: with country code)",
        "save": "Continue", "message": "Type your message", "send": "Send", "closed": "This website cannot notify you when it is closed. Open it again to see new messages.",
        "private": "Your chat is only in this browser.", "change": "Change my number", "you": "You", "bot": "Saatchi", "waiting": "Writing an answer...",
        "offline": "No connection. Please try again.", "hello": "Hello! I am Saatchi, {name}'s assistant. Ask me anything about the work, or book with the price list.",
        "s_price": "Price", "s_time": "Time", "s_address": "Address", "s_booked": "Booked",
        "danger": "Sparks or a burning smell?", "danger_do": "Switch off the main switch first and stay away from the board.", "danger_tell": "Tell {first} now",
        "danger_say": "Emergency: there are sparks or a burning smell.", "chat": "Chat", "contact": "So that {first} can reach you",
        "demo": "Saatchi demo", "demo_for": "Answering for a sample electrician, {business}. Nobody comes for a booking made here.",
        "f_demo": "Live demo", "f_bot": "Telegram bot", "f_page": "Example: a worker's page made by Saatchi",
        "f_home": "Saatchi, the 24/7 assistant for tradespeople", "f_note": "The electrician in the demo is a sample.",
        "move": "Change time", "cancel": "Cancel booking", "keep": "Keep this time",
        "known_hint": "Already booked with {name} on Telegram? Send /webcode there and type the code in this chat. Then your address and bookings are here too.",
        "contact_why": "Your name and number are used only for the work you ask {name} to do, and only {name} gets them.",
        "door": "Door / flat number", "building": "Apartment / building name", "street": "Street", "area": "Area", "landmark": "Landmark", "pin": "PIN code", "optional": "optional",
        "e_door": "Please enter the door or flat number.", "e_street": "Please enter the street.", "e_area": "Please enter the area.", "e_pin": "A PIN code has 6 digits.", "pick_address": "Please choose the same or a different address.",
    },
    language.TANGLISH: {
        "languages": "Mozhi", "cta": "Chat and book", "footer_safe": "Spark illa burning smell varudha? Mudhalla main switch off pannunga, board pakkam pogaadheenga.",
        "footer_ai": "Chat-la badhil ezhudhuradhu {first}-oda AI assistant, Saatchi.", "hours": "{days}, {open} - {close}",
        "title": "Saatchi demo: vilai and booking",
        "no_price": "Vilai kelunga", "no_price_h": "Idhukku {first} fixed vilai podala. Neram select panni anuppunga, {first} badhil indha chat-la varum. Adhu varai edhuvum book aagaadhu.",
        "panel": "Vilai and booking", "service": "Venum-gra velaiya select pannunga", "quantity": "Ethana?", "total": "Rs. {n}", "total_h": "Motha labour",
        "parts": "Parts extra. Final price nerla confirm aagum.", "choose": "Neram select pannunga", "day": "Naal", "time": "Neram",
        "none": "Indha naal free neram illa. Vera naal select pannunga.", "address": "Velai nadakkura address", "book": "Book pannunga",
        "pick": "Neram select pannunga.", "name": "Unga peyar", "phone": "Mobile number (vera country-na country code-oda)",
        "save": "Continue", "message": "Unga message", "send": "Anuppu", "closed": "Indha page mooditta notification varaadhu. Pudhu messages-ku thirumba open pannunga.",
        "private": "Unga chat indha browser-la mattum dhaan irukkum.", "change": "En number-a maathanum", "you": "Neenga", "bot": "Saatchi", "waiting": "Badhil varudhu...",
        "offline": "Connection illa. Thirumba try pannunga.", "hello": "Vanakkam! Naan Saatchi, {name}-oda assistant. Velai pathi edhuvum kelunga, illa price list moolama book pannunga.",
        "s_price": "Vilai", "s_time": "Neram", "s_address": "Address", "s_booked": "Booked",
        "danger": "Spark illa burning smell varudha?", "danger_do": "Mudhalla main switch off pannunga, board pakkam pogaadheenga.", "danger_tell": "{first}-kitta ippove sollunga",
        "danger_say": "Emergency: spark illa burning smell varudhu.", "chat": "Chat", "contact": "{first} ungala contact panna",
        "demo": "Saatchi demo", "demo_for": "Sample electrician {business}-kaaga badhil solludhu. Inga book pannina yaarum vara maattaanga.",
        "f_demo": "Live demo", "f_bot": "Telegram bot", "f_page": "Example: Saatchi senja oru worker page",
        "f_home": "Saatchi, 24/7 assistant", "f_note": "Demo-la irukka electrician oru sample.",
        "move": "Neram maathu", "cancel": "Booking cancel pannu", "keep": "Indha neramey irukkattum",
        "known_hint": "Munnadi Telegram-la {name}-kitta book pannirukeengala? Anga /webcode anuppi, vara code-a indha chat-la type pannunga. Unga address, bookings ingayum varum.",
        "contact_why": "Unga peyar, number {name}-kitta neenga kekkura velaikku mattum dhaan. {name} mattum dhaan adha paapaar.",
        "door": "Door / flat number", "building": "Apartment / building peyar", "street": "Street", "area": "Area", "landmark": "Landmark", "pin": "PIN code", "optional": "venumna mattum",
        "e_door": "Door illa flat number kudunga.", "e_street": "Street peyar kudunga.", "e_area": "Area peyar kudunga.", "e_pin": "PIN code-ku 6 digits venum.", "pick_address": "Adhe address-a illa vera address-a nu select pannunga.",
    },
    language.TAMIL: {
        "languages": "மொழி", "cta": "சாட் செய்து புக் செய்ய", "footer_safe": "தீப்பொறி அல்லது எரியும் வாசனையா? முதலில் மெயின் ஸ்விட்சை அணைத்துவிட்டு, போர்டிலிருந்து விலகி இருங்கள்.",
        "footer_ai": "சாட்டில் பதில் எழுதுவது {first} அவர்களின் AI உதவியாளர் Saatchi.", "hours": "{days}, {open} - {close}",
        "title": "Saatchi டெமோ: விலை மற்றும் புக்கிங்",
        "no_price": "விலை கேளுங்கள்", "no_price_h": "இதற்கு {first} நிலையான விலை சொல்லவில்லை. நேரத்தைத் தேர்ந்தெடுத்து அனுப்புங்கள், {first} அவர்களின் பதில் இந்தச் சாட்டில் வரும். அதுவரை எதுவும் புக் ஆகாது.",
        "panel": "விலை மற்றும் புக்கிங்", "service": "வேண்டிய வேலையைத் தேர்ந்தெடுங்கள்", "quantity": "எத்தனை?", "total": "Rs. {n}", "total_h": "மொத்த கூலி",
        "parts": "பொருட்களுக்கு தனி விலை. இறுதி விலை நேரில் உறுதி செய்யப்படும்.", "choose": "நேரத்தைத் தேர்ந்தெடு", "day": "நாள்", "time": "நேரம்",
        "none": "இந்த நாளில் காலி நேரம் இல்லை. வேறு நாளைத் தேர்ந்தெடுங்கள்.", "address": "வேலை நடக்கும் முகவரி", "book": "புக் செய்",
        "pick": "நேரத்தைத் தேர்ந்தெடுங்கள்.", "name": "உங்கள் பெயர்", "phone": "மொபைல் எண் (வேறு நாட்டு எண்: நாட்டுக் குறியீட்டுடன்)",
        "save": "தொடர்க", "message": "உங்கள் செய்தி", "send": "அனுப்பு", "closed": "இந்தப் பக்கம் மூடியிருந்தால் அறிவிப்பு வராது. புதிய செய்திகளுக்கு மீண்டும் திறக்கவும்.",
        "private": "உங்கள் சாட் இந்த பிரவுசரில் மட்டுமே இருக்கும்.", "change": "என் எண்ணை மாற்று", "you": "நீங்கள்", "bot": "Saatchi", "waiting": "பதில் எழுதப்படுகிறது...",
        "offline": "இணைப்பு இல்லை. மீண்டும் முயற்சி செய்யுங்கள்.", "hello": "வணக்கம்! நான் Saatchi, {name} அவர்களின் உதவியாளர். வேலை பற்றி எதையும் கேளுங்கள், அல்லது விலைப் பட்டியல் மூலம் புக் செய்யுங்கள்.",
        "s_price": "விலை", "s_time": "நேரம்", "s_address": "முகவரி", "s_booked": "புக் ஆனது",
        "danger": "தீப்பொறி, எரியும் வாசனையா?", "danger_do": "முதலில் மெயின் ஸ்விட்சை அணைத்துவிட்டு, போர்டிலிருந்து விலகி இருங்கள்.", "danger_tell": "{first} அவர்களிடம் இப்போதே சொல்",
        "danger_say": "அவசரம்: தீப்பொறி அல்லது எரியும் வாசனை வருகிறது.", "chat": "சாட்", "contact": "{first} உங்களைத் தொடர்பு கொள்ள",
        "demo": "Saatchi டெமோ", "demo_for": "மாதிரி எலக்ட்ரீஷியன் {business} சார்பில் பதில் சொல்கிறது. இங்கே புக் செய்தால் யாரும் வரமாட்டார்கள்.",
        "f_demo": "நேரடி டெமோ", "f_bot": "Telegram பாட்", "f_page": "உதாரணம்: Saatchi உருவாக்கிய பக்கம்",
        "f_home": "Saatchi, 24 மணி நேர உதவியாளர்", "f_note": "டெமோவில் உள்ள எலக்ட்ரீஷியன் ஒரு மாதிரி.",
        "move": "நேரத்தை மாற்று", "cancel": "புக்கிங்கை ரத்து செய்", "keep": "இந்த நேரமே இருக்கட்டும்",
        "known_hint": "முன்பே Telegram-இல் {name} அவர்களிடம் புக் செய்திருக்கிறீர்களா? அங்கே /webcode அனுப்பி, வரும் குறியீட்டை இந்த சாட்டில் எழுதுங்கள். உங்கள் முகவரியும் புக்கிங்குகளும் இங்கேயும் வரும்.",
        "contact_why": "உங்கள் பெயரும் எண்ணும் நீங்கள் {name} அவர்களிடம் கேட்கும் வேலைக்கு மட்டுமே. அவை {name} அவர்களுக்கு மட்டுமே கொடுக்கப்படும்.",
        "door": "கதவு / ஃபிளாட் எண்", "building": "அபார்ட்மென்ட் / கட்டிடத்தின் பெயர்", "street": "தெரு", "area": "பகுதி", "landmark": "அருகிலுள்ள அடையாளம்", "pin": "PIN குறியீடு", "optional": "விருப்பமானால்",
        "e_door": "கதவு அல்லது ஃபிளாட் எண்ணைக் கொடுங்கள்.", "e_street": "தெருவின் பெயரைக் கொடுங்கள்.", "e_area": "பகுதியின் பெயரைக் கொடுங்கள்.", "e_pin": "PIN குறியீட்டில் 6 இலக்கங்கள் வேண்டும்.", "pick_address": "அதே முகவரியா, வேறு முகவரியா என்று தேர்ந்தெடுங்கள்.",
    },
    language.HINDI: {
        "languages": "भाषा", "cta": "चैट करके बुक कीजिए", "footer_safe": "चिंगारी या जलने की बदबू? पहले मेन स्विच बंद कीजिए और बोर्ड से दूर रहिए।",
        "footer_ai": "चैट में जवाब {first} का AI सहायक Saatchi लिखता है।", "hours": "{days}, {open} से {close}",
        "title": "Saatchi डेमो: कीमत और बुकिंग",
        "no_price": "कीमत पूछिए", "no_price_h": "इसके लिए {first} ने तय कीमत नहीं बताई है। समय चुनकर भेजिए, {first} का जवाब इसी चैट में आएगा। उससे पहले कुछ बुक नहीं होगा।",
        "panel": "कीमत और बुकिंग", "service": "जो काम चाहिए उसे चुनिए", "quantity": "कितने?", "total": "Rs. {n}", "total_h": "कुल मज़दूरी",
        "parts": "सामान अलग से। अंतिम कीमत मौके पर तय होगी।", "choose": "समय चुनिए", "day": "दिन", "time": "समय",
        "none": "इस दिन कोई समय खाली नहीं है। दूसरा दिन चुनिए।", "address": "काम की जगह का पता", "book": "बुक कीजिए",
        "pick": "समय चुनिए।", "name": "आपका नाम", "phone": "मोबाइल नंबर (दूसरे देश का नंबर: देश कोड के साथ)",
        "save": "आगे बढ़िए", "message": "आपका संदेश", "send": "भेजिए", "closed": "यह पेज बंद होने पर सूचना नहीं आएगी। नए संदेशों के लिए इसे फिर से खोलिए।",
        "private": "आपकी चैट सिर्फ़ इसी ब्राउज़र में है।", "change": "मेरा नंबर बदलें", "you": "आप", "bot": "Saatchi", "waiting": "जवाब लिखा जा रहा है...",
        "offline": "कनेक्शन नहीं है। फिर से कोशिश कीजिए।", "hello": "नमस्ते! मैं Saatchi हूँ, {name} का सहायक। काम के बारे में कुछ भी पूछिए, या कीमत की सूची से बुक कीजिए।",
        "s_price": "कीमत", "s_time": "समय", "s_address": "पता", "s_booked": "बुक हुआ",
        "danger": "चिंगारी या जलने की बदबू?", "danger_do": "पहले मेन स्विच बंद कीजिए और बोर्ड से दूर रहिए।", "danger_tell": "{first} को अभी बताइए",
        "danger_say": "इमरजेंसी: चिंगारी या जलने की बदबू आ रही है।", "chat": "चैट", "contact": "ताकि {first} आपसे संपर्क कर सकें",
        "demo": "Saatchi डेमो", "demo_for": "नमूने के इलेक्ट्रीशियन {business} की ओर से जवाब देता है। यहाँ बुक करने पर कोई नहीं आएगा।",
        "f_demo": "लाइव डेमो", "f_bot": "Telegram बॉट", "f_page": "उदाहरण: Saatchi का बनाया एक पेज",
        "f_home": "Saatchi, 24 घंटे का सहायक", "f_note": "डेमो का इलेक्ट्रीशियन एक नमूना है।",
        "move": "समय बदलिए", "cancel": "बुकिंग रद्द कीजिए", "keep": "यही समय रहने दीजिए",
        "known_hint": "पहले Telegram पर {name} से बुक किया है? वहाँ /webcode भेजिए और जो कोड आए उसे इस चैट में लिखिए। आपका पता और बुकिंग यहाँ भी आ जाएँगी।",
        "contact_why": "आपका नाम और नंबर सिर्फ़ उस काम के लिए है जो आप {name} से करवाते हैं, और सिर्फ़ {name} को दिया जाता है।",
        "door": "घर / फ्लैट नंबर", "building": "अपार्टमेंट / इमारत का नाम", "street": "सड़क / गली", "area": "इलाका", "landmark": "पास की पहचान", "pin": "पिन कोड", "optional": "ज़रूरी नहीं",
        "e_door": "घर या फ्लैट नंबर डालिए।", "e_street": "सड़क या गली का नाम डालिए।", "e_area": "इलाके का नाम डालिए।", "e_pin": "पिन कोड में 6 अंक होते हैं।", "pick_address": "वही पता या दूसरा पता चुनिए।",
    },
}


# What differs on the pages of a real worker: nothing there is a sample
_REAL = {
    language.ENGLISH: {"title": "{business}: price and booking", "f_page": "{business}", "f_note": "{business} uses Saatchi, a 24/7 assistant for tradespeople."},
    language.TANGLISH: {"title": "{business}: vilai and booking", "f_page": "{business}", "f_note": "{business} Saatchi-a use panraanga, 24/7 assistant."},
    language.TAMIL: {"title": "{business}: விலை மற்றும் புக்கிங்", "f_page": "{business}", "f_note": "{business} பயன்படுத்துவது Saatchi, 24 மணி நேர உதவியாளர்."},
    language.HINDI: {"title": "{business}: कीमत और बुकिंग", "f_page": "{business}", "f_note": "{business} Saatchi का इस्तेमाल करते हैं, 24 घंटे का सहायक।"},
}


_POSTAL = {  # outside India
    language.ENGLISH: ("Postal code", "Please check the postal code."), language.TANGLISH: ("Postal code", "Postal code-a check pannunga."),
    language.TAMIL: ("அஞ்சல் குறியீடு", "அஞ்சல் குறியீட்டைச் சரிபாருங்கள்."), language.HINDI: ("पोस्टल कोड", "पोस्टल कोड जाँचिए।"),
}


def is_sample(worker: dict) -> bool:
    return worker.get("id", workers.RAVI) == workers.RAVI


def page_url(worker: dict) -> str:
    """/kumar, or /w/kumar when the name belongs to a page of Saatchi. /w/kumar always works: it is on printed QR codes."""
    if is_sample(worker):
        return WORKER
    return f"/w/{worker['id']}" if worker["id"] in workers.RESERVED else f"/{worker['id']}"


def chat_url(worker: dict) -> str:
    return CHAT if is_sample(worker) else page_url(worker) + CHAT


def bot_url(worker: dict) -> str:
    """The bot, and for a real worker the link that makes the visitor their customer there."""
    return BOT if is_sample(worker) else f"{BOT}?start=w_{worker['id']}"


def _days_text(days: list[str], lang: str) -> str:
    """'Mon - Sat', or every day by name when there is a gap"""
    at = [WEEK.index(d) for d in days]
    if len(at) > 2 and at == list(range(at[0], at[-1] + 1)):
        return f"{day(days[0], lang)} - {day(days[-1], lang)}"
    return ", ".join(day(d, lang) for d in days)


def areas(worker: dict) -> list[str]:
    """'Velachery, Adyar, Guindy and Tambaram (Chennai)' -> the four names"""
    return [a.strip() for a in worker["area"].partition("(")[0].replace(" and ", ",").split(",") if a.strip()]


def city(worker: dict) -> str:
    return worker["area"].partition("(")[2].rstrip(") ")


def price(worker: dict, amount: int) -> str:
    return countries.money(worker.get("country") or countries.INDIA, amount)


def mark(worker: dict) -> str:
    """What stands before an amount on a page. Never a line break before the number."""
    return countries.mark(worker.get("country") or countries.INDIA).replace(" ", "\u00a0")


def fill(worker: dict, lang: str, table: dict) -> dict:
    """Put the worker's facts into the texts of one language."""
    wh = worker["working_hours"]
    facts = {
        "name": worker["name"], "business": worker["business"], "first": worker["name"].split()[0] if is_sample(worker) else worker["name"], "limit": worker.get("auto_approve_limit", 2000),
        "visit": worker["rate_card"].get("visit_charge", {}).get("price", ""), "city": word(city(worker), lang),
        "areas": ", ".join(word(a, lang) for a in areas(worker)),
        "days": _days_text(wh["days"], lang), "open": language.clock(wh["start"]), "close": language.clock(wh["end"]),
    }
    facts["hours"] = TEXTS[lang]["hours"].format(**facts)
    out = {}
    for key, text in table.items():
        for fact, value in facts.items():
            text = text.replace("{" + fact + "}", str(value))
        out[key] = text.replace("Rs. ", mark(worker))
    return {**out, "areas": facts["areas"], "trade": ", ".join(word(trade, lang) for trade in workers.trades(worker))}


def texts(worker: dict, lang: str) -> dict:
    """The texts of the chat, header and footer."""
    table = TEXTS[lang] if is_sample(worker) else {**TEXTS[lang], **_REAL[lang]}
    if (worker.get("country") or countries.INDIA) != countries.INDIA:
        table = {**table, "pin": _POSTAL[lang][0], "e_pin": _POSTAL[lang][1]}
    return fill(worker, lang, table)


def of_request(request: Request) -> str:
    """?lang=tamil, or else the language of the browser."""
    lang = request.query_params.get("lang")
    if lang in language.ALL:
        return lang
    first = request.headers.get("accept-language", "").split(",")[0].split("-")[0].strip().lower()
    return {"ta": language.TAMIL, "hi": language.HINDI}.get(first, language.ENGLISH)


def file_url(name: str) -> str:
    return f"/static/{name}?v={hashlib.sha256(FILES[name].read_bytes()).hexdigest()[:10]}"


# The customer's pink copy and the worker's yellow copy. Where they meet is Saatchi
MARK = ('<svg class="mark" viewBox="0 0 34 30" aria-hidden="true"><path fill="#ffb8cc" d="M0 0h23v21H0z"/><path fill="#ffd23f" d="M11 9h23v21H11z"/>'
        '<path fill="#f5521d" d="M11 9h12v12H11z"/></svg>')


def _header(worker: dict, t: dict, lang: str, here: str) -> str:
    page, chat, sample = page_url(worker), chat_url(worker), is_sample(worker)
    own = {WORKER: page, CHAT: chat}.get(here, here)
    links = "".join(f'<a href="{own}?lang={code}" data-lang="{code}" lang="{CODES[code]}"{" aria-current=true" * (code == lang)}>{NAMES[code]}</a>'
                    for code in language.ALL)
    if here == CHAT and not sample:
        who = f'<a class="who" href="{page}?lang={lang}"><strong>{escape(worker["business"])}</strong></a>'
    elif here == WORKER:  # the sample worker's own page; the name itself is its headline
        who = f'<a class="who" href="{page}?lang={lang}"><strong>{escape(worker["business"])}</strong></a>'
    else:
        who = f'<a class="who" href="{HOME}?lang={lang}">{MARK}<strong{" data-t=demo" * (here == CHAT)}>{escape(t["demo"] if here == CHAT else "Saatchi")}</strong></a>'
    button = f'<a class="go cta" href="{chat}?lang={lang}">{escape(t["cta"] if here == WORKER else t["try"])}</a>' if here in (HOME, WORKER) else ""
    note = f'<p class="for" data-t="demo_for">{escape(t["demo_for"])}</p>' if here == CHAT and sample else ""
    return f"""<header class="sign">
  {who}{button}{note}
  <nav class="langs" aria-label="{escape(t["languages"])}">{links}</nav>
</header>"""


def _footer(worker: dict, t: dict, lang: str, here: str) -> str:
    """Saatchi's own, on every page."""
    sample = is_sample(worker)
    links = [(f"{HOME}?lang={lang}", "f_home"), (f"{CHAT}?lang={lang}", "f_demo"), (bot_url(worker), "f_bot"), (f"{page_url(worker)}?lang={lang}", "f_page")]
    if not sample:  # their customers must not end up at the sample
        links = [link for link in links if link[1] != "f_demo"]
    here = {WORKER: page_url(worker), CHAT: chat_url(worker)}.get(here, here)
    return f"""<footer class="foot">
  <p class="foot-name">{MARK}Saatchi</p>
  <ul>{"".join(f'<li><a href="{url}" data-t="{key}">{escape(t[key])}</a></li>' for url, key in links if url.partition("?")[0] != here)}</ul>
  <p data-t="f_note">{escape(t["f_note"])}</p>
</footer>"""


def render(name: str, worker: dict, lang: str, here: str, more: dict | None = None, **html: str) -> str:
    """pages/<name>.html with {{text}} for a text and {{{html}}} for ready HTML."""
    t = {**texts(worker, lang), **(more or {})}
    page = (PAGES / f"{name}.html").read_text(encoding="utf-8")
    ready = {**html, "header": _header(worker, t, lang, here), "footer": _footer(worker, t, lang, here), "site.css": file_url("site.css"),
             "page.css": file_url(f"{name}.css"), "font": "/static/fonts/anek-latin-text.woff2", "bot": bot_url(worker), "chat": chat_url(worker), "join": f"{BOT}?start=join",
             "danger_off": "" if "Electrician" in workers.trades(worker) else " hidden", "code": CODES[lang], "lang": lang}
    if f"{name}.js" in FILES:
        ready["page.js"] = file_url(f"{name}.js")
    # <!--sample-->...<!--end--> is only on the sample worker's page, <!--real-->...<!--end--> only on the others
    page = re.sub(rf"<!--{'real' if is_sample(worker) else 'sample'}-->.*?<!--end-->", "", page, flags=re.DOTALL)
    page = re.sub(r"<!--(?:sample|real|end)-->", "", page)
    for key, value in ready.items():
        page = page.replace("{{{" + key + "}}}", value)
    for key, value in t.items():
        page = page.replace("{{" + key + "}}", escape(value))
    return page


def json_data(value) -> str:
    """For a <script type="application/json">"""
    return json.dumps(value, ensure_ascii=False).replace("<", "\\u003c")


def send_file(name: str) -> Response:
    if name not in FILES:
        raise HTTPException(404)
    return Response(FILES[name].read_bytes(), media_type=_TYPES[FILES[name].suffix], headers={"Cache-Control": "public, max-age=31536000, immutable"})
