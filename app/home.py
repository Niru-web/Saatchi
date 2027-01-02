"""Saatchi's own home page: what the product does, told as one sample job.

The messages come from pages/story.json, which make_story.py writes with the product's own code. The pictures of the chat
are screenshots of /chat. Only what works today may be claimed here; WhatsApp is marked as coming next.
"""
import json
from html import escape

from fastapi import Request
from fastapi.responses import HTMLResponse

from . import language, site

TEXTS = {
    language.ENGLISH: {
        "join": "I am a worker: join Saatchi", "join_p": "Fill in a form with your work, area, hours and your own prices. The last step connects your Telegram, because your bookings and alerts arrive there. We check it, then you get your own page, link and QR code for your customers.",
        "join_go": "Fill in the form", "need": "I need work done", "find": "Find a worker", "need_p": "Open the link or scan the QR code that your worker gave you. Ask, see the price and book there, without an account. No link yet? Find a worker by area and work, or try our sample electrician.",
        "title": "Saatchi: a 24/7 assistant for tradespeople",
        "h1": "You do the work. Saatchi handles the customers and the paperwork.",
        "lead": "A 24/7 assistant for electricians, plumbers and other tradespeople, in any country. It answers, quotes, books, reminds and writes the invoice while you work.",
        "try": "Try the live demo", "bot": "Open the Telegram bot",
        "customer": "Customer", "customer_p": "Asks, books, confirms, pays", "saatchi_p": "Answers day and night", "worker": "You", "worker_p": "Say YES and do the work",
        "story": "One job, from the first question to the rating",
        "story_p": "These are screens of the demo and the exact messages Saatchi sends. {name}, the customer and the Job ID are samples.",
        "ask": "A customer asks for six fans", "ask_p": "On the website or on Telegram. On Telegram a voice note works too.", "ask_alt": "Screen of the demo chat: a customer asks for six ceiling fans",
        "quote": "The price comes from your rate card", "quote_p": "The price on your card times the number of fans. The customer sees the total before booking.", "quote_sum": "{n} ceiling fans at Rs. {price}", "quote_alt": "Screen of the demo: six ceiling fans, total labour",
        "yes": "A big job waits for your YES", "yes_p": "Above Rs. {limit} in this demo, nothing is booked before the worker taps YES. Emergencies and work that needs a visit are asked too.", "then": "The customer hears at once",
        "book": "Booked. One copy for each.", "copy_c": "Customer's copy", "copy_w": "Worker's copy",
        "remind": "Two reminders, so nobody forgets", "r1": "the evening before", "r2": "1 hour", "r2_p": "before the job", "remind_p": "Telegram shows a notification. On the website the reminder waits in the chat.",
        "bill": "Done, confirmed, invoiced", "b1": "The worker writes", "b2": "The customer is asked", "b3": "and answers", "b4": "The PDF invoice follows, with a UPI QR when a UPI ID is set", "bill_alt": "Sample invoice from Saatchi for Rs. 2100 with a UPI QR",
        "pay": "You check the money. Then comes the rating.", "pay_p": "When the customer writes PAID, the worker is asked to check. Only the worker can mark it as paid.",
        "day": "Your side of the day", "seven": "7:00 AM", "seven_p": "Today's jobs in one message, every morning.",
        "leave": "Say it in a voice note", "leave_p": "\"Tomorrow leave\". Saatchi takes no bookings for that day.",
        "change": "Customers cancel and move on their own", "change_p": "Up to 2 hours before the job. You get a message, and the time is free again.",
        "tanglish": "Messages to the worker are in Tanglish.",
        "where": "Where it works", "web": "Website chat", "now": "Works today", "next": "Coming next", "langs": "Customers choose English, Tamil, Tanglish or Hindi.",
        "state": "What you can see today", "state_p": "Workers can join on this website or on Telegram, and each gets an own page. The electrician on this page is a sample.", "example": "Example: a worker's page made by Saatchi",
    },
    language.TANGLISH: {
        "join": "Naan worker: Saatchi-la seranum", "join_p": "Unga velai, area, neram, unga vilai ellam oru form-la podunga. Kadaisi step-la unga Telegram-a connect pannunga, bookings and alerts anga dhaan varum. Naanga check panna apram, unga customers-ku kudukka sondha page, link, QR code kidaikkum.",
        "join_go": "Form fill pannunga", "need": "Enakku oru velai senju tharanum", "find": "Worker thedunga", "need_p": "Unga worker kudutha link-a open pannunga illa QR code scan pannunga. Anga kelunga, vilai paarunga, book pannunga, account thevai illa. Link illaya? Area and velai vachu worker thedunga, illa sample electrician-oda try pannunga.",
        "title": "Saatchi: 24/7 assistant",
        "h1": "Neenga velaiya paarunga. Customers-um bill-um Saatchi paathukkum.",
        "lead": "Endha naatla irundhaalum, electricians, plumbers and matha velai seiravangalukku 24/7 assistant. Neenga velai seiyumbodhe badhil sollum, vilai sollum, book pannum, nyabagam paduthum, invoice podum.",
        "try": "Live demo try pannunga", "bot": "Telegram bot open pannunga",
        "customer": "Customer", "customer_p": "Kekkuraanga, book panraanga, pay panraanga", "saatchi_p": "Raathiri pagal badhil sollum", "worker": "Neenga", "worker_p": "YES sollunga, velaiya mudinga",
        "story": "Oru job: mudhal kelvi-la irundhu rating varai",
        "story_p": "Idhu demo-oda screens, Saatchi anuppura adhe messages. {name}, customer and Job ID ellaam sample.",
        "ask": "Customer aaru fan kekkuraanga", "ask_p": "Website-la illa Telegram-la. Telegram-la voice note-um anuppalaam.", "ask_alt": "Demo chat screen: customer aaru ceiling fan kekkuraanga",
        "quote": "Unga rate card vilai dhaan", "quote_p": "Card-la irukka vilai, ethana fan-o adhaala perukkum. Book pannum munnaadiye customer motha vilaiya paappaanga.", "quote_sum": "{n} ceiling fan, onnu Rs. {price}", "quote_alt": "Demo screen: aaru ceiling fan, motha labour",
        "yes": "Periya velai-na unga YES venum", "yes_p": "Indha demo-la Rs. {limit}-ku mela pona, worker YES tap pannaama book aagaadhu. Emergency and nerla paakka vendiya velaikkum kekkum.", "then": "Customer-ku udane theriyum",
        "book": "Book aagiduchu. Aalukku oru copy.", "copy_c": "Customer copy", "copy_w": "Worker copy",
        "remind": "Rendu reminder, yaarum marakka maattaanga", "r1": "mudhal naal saayangaalam", "r2": "1 mani neram", "r2_p": "velaikku munnaadi", "remind_p": "Telegram-la notification varum. Website-la reminder chat-la irukkum.",
        "bill": "Mudinjadhu, confirm aachu, invoice vandhadhu", "b1": "Worker anuppuvaanga", "b2": "Customer-kitta kekkum", "b3": "avanga badhil", "b4": "PDF invoice varum, UPI ID irundha UPI QR-oda", "bill_alt": "Saatchi-oda sample invoice, Rs. 2100, UPI QR",
        "pay": "Kaasu vandhadha neenga paarunga. Appuram rating.", "pay_p": "Customer PAID nu anuppina, worker check panna sollum. Worker mattum dhaan paid nu podalaam.",
        "day": "Unga pakkam", "seven": "7:00 AM", "seven_p": "Dhinamum kaalaila, innaiku jobs ore message-la.",
        "leave": "Voice note-la sollunga", "leave_p": "Andha naal Saatchi booking edukkaadhu.",
        "change": "Cancel, neram maathuradhu ellaam customer pannuvaanga", "change_p": "Velaikku 2 mani neram munnaadi varai. Ungalukku message varum, andha neram thirumba free.",
        "tanglish": "Worker-ku varra messages Tanglish-la irukkum.",
        "where": "Enga velai seiyum", "web": "Website chat", "now": "Ippo velai seiyudhu", "next": "Adutha varudhu", "langs": "Customers English, Tamil, Tanglish illa Hindi select pannalaam.",
        "state": "Innaiku enna paakkalaam", "state_p": "Workers indha website-la illa Telegram-la seralaam, ovvorutharukkum sondha page kidaikkum. Indha page-la irukka electrician oru sample.", "example": "Example: Saatchi senja oru worker page",
    },
    language.TAMIL: {
        "join": "நான் வேலையாள்: Saatchi-யில் சேர வேண்டும்", "join_p": "உங்கள் வேலை, பகுதி, நேரம், உங்கள் விலையை ஒரு படிவத்தில் நிரப்புங்கள். கடைசிப் படியில் உங்கள் Telegram-ஐ இணையுங்கள், புக்கிங்கும் தகவல்களும் அங்கேதான் வரும். நாங்கள் சரிபார்த்த பிறகு, உங்கள் வாடிக்கையாளர்களுக்குக் கொடுக்க சொந்தப் பக்கம், லிங்க், QR கோடு கிடைக்கும்.",
        "join_go": "படிவத்தை நிரப்புங்கள்", "need": "எனக்கு ஒரு வேலை செய்து தர வேண்டும்", "find": "வேலையாளைத் தேடுங்கள்", "need_p": "உங்கள் வேலையாள் கொடுத்த லிங்கைத் திறக்கவும் அல்லது QR கோடை ஸ்கேன் செய்யவும். அங்கே கேளுங்கள், விலை பாருங்கள், புக் செய்யுங்கள், கணக்கு தேவையில்லை. லிங்க் இல்லையா? பகுதியையும் வேலையையும் வைத்துத் தேடுங்கள், அல்லது மாதிரி எலக்ட்ரீஷியனுடன் முயற்சி செய்யுங்கள்.",
        "title": "Saatchi: தொழிலாளர்களுக்கான 24 மணி நேர உதவியாளர்",
        "h1": "நீங்கள் வேலையைப் பாருங்கள். வாடிக்கையாளர், பில் இரண்டையும் Saatchi கவனிக்கும்.",
        "lead": "எந்த நாட்டில் இருந்தாலும், எலக்ட்ரீஷியன், பிளம்பர் மற்றும் பிற தொழிலாளர்களுக்கான 24 மணி நேர உதவியாளர். நீங்கள் வேலை செய்யும்போதே பதில், விலை, புக்கிங், நினைவூட்டல், இன்வாய்ஸ் எல்லாம் நடக்கும்.",
        "try": "டெமோவைப் பாருங்கள்", "bot": "Telegram பாட்டைத் திற",
        "customer": "வாடிக்கையாளர்", "customer_p": "கேட்பார், புக் செய்வார், பணம் தருவார்", "saatchi_p": "இரவும் பகலும் பதில் சொல்லும்", "worker": "நீங்கள்", "worker_p": "YES சொல்லி வேலையை முடியுங்கள்",
        "story": "ஒரு வேலை: முதல் கேள்வி முதல் ரேட்டிங் வரை",
        "story_p": "இவை டெமோவின் திரைகள், Saatchi அனுப்பும் அதே செய்திகள். {name}, வாடிக்கையாளர், Job ID எல்லாம் மாதிரி.",
        "ask": "ஒருவர் ஆறு ஃபேன் கேட்கிறார்", "ask_p": "வெப்சைட்டில் அல்லது Telegram-இல். Telegram-இல் குரல் செய்தியும் அனுப்பலாம்.", "ask_alt": "டெமோ சாட்: ஆறு சீலிங் ஃபேன் கேட்கிறார்",
        "quote": "விலை உங்கள் பட்டியலில் இருந்து வரும்", "quote_p": "பட்டியலில் உள்ள விலை, ஃபேன் எண்ணிக்கையால் பெருக்கப்படும். புக் செய்யும் முன்பே வாடிக்கையாளர் மொத்தத்தைப் பார்ப்பார்.", "quote_sum": "{n} சீலிங் ஃபேன், ஒன்றுக்கு Rs. {price}", "quote_alt": "டெமோ திரை: ஆறு சீலிங் ஃபேன், மொத்த கூலி",
        "yes": "பெரிய வேலைக்கு உங்கள் YES வேண்டும்", "yes_p": "இந்த டெமோவில் Rs. {limit}-க்கு மேல் போனால், YES தட்டாமல் புக் ஆகாது. அவசர வேலைக்கும் நேரில் பார்க்க வேண்டிய வேலைக்கும் கேட்கும்.", "then": "வாடிக்கையாளருக்கு உடனே தெரியும்",
        "book": "புக் ஆனது. ஆளுக்கு ஒரு நகல்.", "copy_c": "வாடிக்கையாளர் நகல்", "copy_w": "உங்கள் நகல்",
        "remind": "இரண்டு நினைவூட்டல், யாரும் மறக்க மாட்டார்கள்", "r1": "முந்தைய நாள் மாலை", "r2": "1 மணி", "r2_p": "நேரம் முன்பு", "remind_p": "Telegram-இல் அறிவிப்பு வரும். வெப்சைட்டில் நினைவூட்டல் சாட்டில் இருக்கும்.",
        "bill": "முடிந்தது, உறுதியானது, இன்வாய்ஸ் வந்தது", "b1": "வேலை செய்தவர் அனுப்புவது", "b2": "வாடிக்கையாளரிடம் கேட்பது", "b3": "அவரின் பதில்", "b4": "PDF இன்வாய்ஸ் வரும், UPI ID இருந்தால் UPI QR உடன்", "bill_alt": "Saatchi மாதிரி இன்வாய்ஸ், Rs. 2100, UPI QR",
        "pay": "பணம் வந்ததா என்று நீங்கள் பாருங்கள். பிறகு ரேட்டிங்.", "pay_p": "வாடிக்கையாளர் PAID என்று அனுப்பினால், உங்களைச் சரிபார்க்கச் சொல்லும். நீங்கள் மட்டுமே பணம் வந்ததாகக் குறிக்க முடியும்.",
        "day": "உங்கள் பக்கம்", "seven": "7:00 AM", "seven_p": "தினமும் காலையில், இன்றைய வேலைகள் ஒரே செய்தியில்.",
        "leave": "குரலில் சொல்லுங்கள்", "leave_p": "\"நாளைக்கு லீவு\". அந்த நாளில் Saatchi புக்கிங் எடுக்காது.",
        "change": "ரத்து, நேர மாற்றம் வாடிக்கையாளரே செய்யலாம்", "change_p": "வேலைக்கு 2 மணி நேரம் முன்பு வரை. உங்களுக்குச் செய்தி வரும், அந்த நேரம் மீண்டும் காலி.",
        "tanglish": "உங்களுக்கு வரும் செய்திகள் Tanglish-இல் இருக்கும்.",
        "where": "எங்கே வேலை செய்கிறது", "web": "வெப்சைட் சாட்", "now": "இன்று வேலை செய்கிறது", "next": "அடுத்து வருகிறது", "langs": "வாடிக்கையாளர்கள் ஆங்கிலம், தமிழ், Tanglish அல்லது இந்தி தேர்ந்தெடுக்கலாம்.",
        "state": "இன்று என்ன பார்க்கலாம்", "state_p": "வேலையாட்கள் இந்த இணையதளத்தில் அல்லது Telegram-ல் சேரலாம், ஒவ்வொருவருக்கும் சொந்தப் பக்கம் கிடைக்கும். இந்தப் பக்கத்தில் உள்ள எலக்ட்ரீஷியன் ஒரு மாதிரி.", "example": "உதாரணம்: Saatchi உருவாக்கிய பக்கம்",
    },
    language.HINDI: {
        "join": "मैं कारीगर हूँ: Saatchi से जुड़ना है", "join_p": "एक फ़ॉर्म में अपना काम, इलाका, समय और अपनी कीमत भरिए। आख़िरी कदम में अपना Telegram जोड़िए, क्योंकि बुकिंग और सूचनाएँ वहीं आती हैं। हमारी जाँच के बाद आपको ग्राहकों के लिए अपना पेज, लिंक और QR कोड मिलेगा।",
        "join_go": "फ़ॉर्म भरिए", "need": "मुझे काम करवाना है", "find": "कारीगर खोजिए", "need_p": "अपने कारीगर का दिया लिंक खोलिए या QR कोड स्कैन कीजिए। वहीं पूछिए, कीमत देखिए और बुक कीजिए, अकाउंट नहीं चाहिए। लिंक नहीं है? इलाके और काम से कारीगर खोजिए, या नमूने के इलेक्ट्रीशियन के साथ आज़माइए।",
        "title": "Saatchi: कारीगरों के लिए 24 घंटे का सहायक",
        "h1": "आप काम कीजिए। ग्राहक और बिल Saatchi सँभालेगा।",
        "lead": "किसी भी देश के इलेक्ट्रीशियन, प्लंबर और दूसरे कारीगरों के लिए 24 घंटे का सहायक। आपके काम करते समय यह जवाब देता है, कीमत बताता है, बुक करता है, याद दिलाता है और इनवॉइस बनाता है।",
        "try": "लाइव डेमो आज़माइए", "bot": "Telegram बॉट खोलिए",
        "customer": "ग्राहक", "customer_p": "पूछता है, बुक करता है, पैसे देता है", "saatchi_p": "दिन-रात जवाब देता है", "worker": "आप", "worker_p": "YES कहिए और काम कीजिए",
        "story": "एक काम: पहले सवाल से रेटिंग तक",
        "story_p": "ये डेमो की स्क्रीन और वही संदेश हैं जो Saatchi भेजता है। {name}, ग्राहक और Job ID नमूने हैं।",
        "ask": "ग्राहक छह पंखे लगवाना चाहता है", "ask_p": "वेबसाइट पर या Telegram पर। Telegram पर बोलकर भी भेज सकते हैं।", "ask_alt": "डेमो चैट की स्क्रीन: ग्राहक छह सीलिंग फैन के लिए पूछता है",
        "quote": "कीमत आपकी रेट लिस्ट से आती है", "quote_p": "लिस्ट की कीमत, पंखों की गिनती से गुणा। ग्राहक बुक करने से पहले कुल रकम देख लेता है।", "quote_sum": "{n} सीलिंग फैन, एक का Rs. {price}", "quote_alt": "डेमो की स्क्रीन: छह सीलिंग फैन, कुल मज़दूरी",
        "yes": "बड़े काम के लिए आपकी YES चाहिए", "yes_p": "इस डेमो में Rs. {limit} से ऊपर का काम YES दबाए बिना बुक नहीं होता। इमरजेंसी और मौके पर देखने वाले काम के लिए भी पूछता है।", "then": "ग्राहक को तुरंत पता चलता है",
        "book": "बुक हुआ। दोनों को एक-एक कॉपी।", "copy_c": "ग्राहक की कॉपी", "copy_w": "आपकी कॉपी",
        "remind": "दो रिमाइंडर, ताकि कोई न भूले", "r1": "एक दिन पहले शाम को", "r2": "1 घंटा", "r2_p": "काम से पहले", "remind_p": "Telegram पर सूचना आती है। वेबसाइट पर रिमाइंडर चैट में मिलता है।",
        "bill": "काम पूरा, पुष्टि, इनवॉइस", "b1": "कारीगर लिखता है", "b2": "ग्राहक से पूछा जाता है", "b3": "उसका जवाब", "b4": "PDF इनवॉइस आता है, UPI ID हो तो UPI QR के साथ", "bill_alt": "Saatchi का नमूना इनवॉइस, Rs. 2100, UPI QR",
        "pay": "पैसे आप देखिए। फिर रेटिंग।", "pay_p": "ग्राहक PAID लिखे तो आपसे जाँचने को कहा जाता है। पेमेंट मिलने की पुष्टि सिर्फ़ आप कर सकते हैं।",
        "day": "आपकी तरफ़", "seven": "7:00 AM", "seven_p": "हर सुबह, आज के सारे काम एक संदेश में।",
        "leave": "बोलकर बताइए", "leave_p": "उस दिन Saatchi कोई बुकिंग नहीं लेता।",
        "change": "ग्राहक खुद रद्द कर या समय बदल सकता है", "change_p": "काम से 2 घंटे पहले तक। आपको संदेश मिलता है और वह समय फिर खाली हो जाता है।",
        "tanglish": "कारीगर को संदेश Tanglish (अंग्रेज़ी अक्षरों में तमिल) में आते हैं।",
        "where": "कहाँ काम करता है", "web": "वेबसाइट चैट", "now": "आज काम करता है", "next": "आगे आएगा", "langs": "ग्राहक अंग्रेज़ी, तमिल, Tanglish या हिन्दी चुन सकते हैं।",
        "state": "आज क्या देख सकते हैं", "state_p": "कारीगर इस वेबसाइट पर या Telegram पर जुड़ सकते हैं, और हर एक को अपना पेज मिलता है। इस पेज का इलेक्ट्रीशियन एक नमूना है।", "example": "उदाहरण: Saatchi का बनाया एक पेज",
    },
}
STORY = json.loads((site.PAGES / "story.json").read_text(encoding="utf-8"))


def add_to(app, worker: dict) -> None:
    @app.get(site.HOME, response_class=HTMLResponse)
    def home(request: Request):
        """Without the database: Render and the keep-awake visit open this address."""
        lang = site.of_request(request)
        story = STORY[lang]
        t = {k: v.replace("{n}", str(story["quantity"])).replace("{price}", str(story["price"])) for k, v in TEXTS[lang].items()}
        t = site.fill(worker, lang, t)
        said = {f"m_{k}": escape(v) for k, v in story.items() if isinstance(v, str)}
        pictures = {f"pic_{name}": site.file_url(f"img/{name}-{lang}.webp") for name in ("ask", "quote")}
        html = site.render("home", worker, lang, site.HOME, t, **said, **pictures, pic_invoice=site.file_url("img/invoice.webp"),
                           total=str(story["total"]))
        return HTMLResponse(html, headers={"Cache-Control": "no-cache", "Vary": "Accept-Language"})
