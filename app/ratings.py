"""Tells a star rating ('5', '5 Super work', '4/5') from a message that only starts with a number
('2 fan install panna evlo aagum?'). Ratings are public, so a message that is not clearly a rating is not one."""
import re

_START = re.compile(
    r"^([1-5])(?!\d)"
    r"(?P<stars>\s*/\s*5(?!\d)|\s*out of 5\b|[\s-]*stars?\b|\s*[⭐★🌟]+\ufe0f?)?"
    r"(?P<text>$|[\s.,!:;-].*$)", re.IGNORECASE | re.DOTALL)
_WORD = re.compile(r"[a-z]+")

# Right after the number, these make it a count, a time or a size
_COUNTED = set("""
    fan fans ceiling exhaust wall switch switches switchboard socket sockets plug plugs light lights tube tubelight bulb
    bulbs led point points mcb inverter inverters geyser geysers ac motor wire wiring board boards room rooms bhk floor
    house houses veedu tap taps pipe pipes leak leaks tank tanks sink sinks toilet toilets door doors window windows
    wall walls coat coats lock locks shelf shelves table tables chair chairs cupboard cupboards job jobs work works velai am pm mani manikku maniku o oclock hour hours minute minutes day days
    naal week weeks month months per peru
""".split())
# Anywhere in the text, these make it a question or a request
_REQUEST = set("""
    evlo evalo evvalavu how much price rate cost quote when eppo enna venum venam vendum need want please book booking
    pannanum pannunga pannuga panna pannalama mudiyuma varanum varuveengala varamudiyuma vaanga can could cancel
    reschedule naalaiku nalaiku naalaikku tomorrow maathanum maatanum podanum
    chahiye kitna kitne kab baje lagana lagwana karna
""".split())
_REVIEW = set("""
    super superb good great nice excellent best better perfect awesome amazing wonderful fantastic neat clean quick fast
    professional polite friendly happy satisfied satisfactory recommend recommended love loved thanks thank thankyou ok
    okay fine average decent well bad poor worst worse late slow rude dirty disappointed unhappy
    nalla nallaa nallaya nallarundhuchu nallarukku romba semma sema sirappu arumai nandri paravala paravalla mosam
    sariyilla pudichirukku thirupthi
    accha acha achha achchha badhiya shandar dhanyavad dhanyawad shukriya
""".split())
_TAMIL_REQUEST = ("எவ்வளவு", "வேண்டும்", "வேணும்", "முடியுமா", "எப்போ", "மணி", "நாளைக்கு", "ணும்", "ுங்க")
# Things and wishes that make a Hindi message a request. "ठीक" and "खराब" are not reviews: "2 पंखे ठीक करने हैं"
_HINDI_REQUEST = ("कितन", "चाहिए", "कब", "बजे", "लगान", "लगवान", "लगाने", "करना", "करने", "करवा", "सकते", "पंख", "स्विच", "लाइट", "बल्ब")
_HINDI_REVIEW = ("अच्छ", "बढ़िया", "बढ\u093cिया", "शानदार", "सुपर", "धन्यवाद", "शुक्रिया", "बेकार", "घटिया", "संतुष्ट")
_TAMIL_REVIEW = ("நல்ல", "சூப்பர்", "அருமை", "சிறப்பு", "நன்றி", "மோசம்", "பரவாயில்லை", "ரொம்ப", "திருப்தி")


def parse(message: str, answering_question: bool = False) -> tuple[int, str] | None:
    """(stars, review text or '') or None when the message is not clearly a rating.

    answering_question: the bot asked something after the rating request, so '2' alone may be the answer to that.
    """
    m = _START.match(message.strip())
    if not m:
        return None
    stars, marked = int(m.group(1)), bool(m.group("stars"))
    text = m.group("text").strip(" \t\r\n.,!:;-")
    if not text:
        return (stars, "") if marked or not answering_question else None
    words = _WORD.findall(text.lower())
    if ("?" in text or text[0].isdigit() or _REQUEST.intersection(words)
            or any(w in text for w in _TAMIL_REQUEST + _HINDI_REQUEST)):
        return None
    if marked:
        return stars, text
    if words and words[0] in _COUNTED and text[0].isascii():
        return None
    if _REVIEW.intersection(words) or any(w in text for w in _TAMIL_REVIEW + _HINDI_REVIEW):
        return stars, text
    return None
