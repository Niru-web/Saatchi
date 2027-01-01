"""Who may use the worker's commands, and what a customer is told when they try one."""
import re

from . import language

COMMANDS = {"/done", "/notdone", "/summary", "/paid", "/testjob", "/reject"}
_PAID = re.compile(r"^(?:/?paid|payment done|done paid)[.!]*(?:\s+(JOB-\w+))?[.!]*$", re.IGNORECASE)

_TEXTS = {
    language.TANGLISH: {
        "refused": "Sorry, indha command {worker} mattum dhaan use panna mudiyum.",
        "told_worker": "Nandri! {job_id} payment ₹{amount} pannitteenga nu {worker}-kitta sollitten. "
                       "Avar check pannitu confirm pannuvaar.",
        "received": "Payment ₹{amount} received for {job_id}! Nandri.\n\n{worker}-oda velai epdi irundhuchu? "
                    "1 to 5 star rating kudukka mudiyuma? (Example: 5 or 5 Super work)",
    },
    language.ENGLISH: {
        "refused": "Sorry, only {worker} can use this command.",
        "told_worker": "Thank you! I told {worker} that you paid ₹{amount} for {job_id}. "
                       "They will check and confirm it.",
        "received": "Payment of ₹{amount} received for {job_id}. Thank you!\n\nHow was {worker}'s work? "
                    "Please give a rating from 1 to 5. (Example: 5 or 5 Super work)",
    },
    language.TAMIL: {
        "refused": "மன்னிக்கவும், இந்த கட்டளையை {worker} மட்டும்தான் பயன்படுத்த முடியும்.",
        "told_worker": "நன்றி! {job_id} வேலைக்கு ₹{amount} செலுத்தியதாக {worker} அவர்களிடம் சொல்லிவிட்டேன். "
                       "அவர் சரிபார்த்து உறுதி செய்வார்.",
        "received": "{job_id} வேலைக்கு ₹{amount} கிடைத்தது. நன்றி!\n\n{worker} செய்த வேலை எப்படி இருந்தது? "
                    "1 முதல் 5 வரை ரேட்டிங் கொடுங்கள். (உதாரணம்: 5 அல்லது 5 Super work)",
    },
    language.HINDI: {
        "refused": "माफ़ कीजिए, यह कमांड सिर्फ़ {worker} इस्तेमाल कर सकते हैं।",
        "told_worker": "धन्यवाद! मैंने {worker} को बता दिया है कि आपने {job_id} के लिए ₹{amount} दे दिए हैं। "
                       "वे देखकर पुष्टि करेंगे।",
        "received": "{job_id} के लिए ₹{amount} मिल गए। धन्यवाद!\n\n{worker} का काम कैसा रहा? "
                    "1 से 5 तक रेटिंग दीजिए। (उदाहरण: 5 या 5 Super work)",
    },
}


def is_worker(user_id, chat_id, worker_chat_id: str) -> bool:
    """The worker's own account in their private chat. Without WORKER_CHAT_ID nobody is the worker."""
    return bool(worker_chat_id) and str(user_id) == str(chat_id) == worker_chat_id


def command_name(text: str) -> str:
    """'/done@MyBot JOB-1 700' -> '/done'"""
    words = text.split()
    return words[0].lower().partition("@")[0] if words else ""


def parse_paid(text: str) -> tuple[bool, str]:
    """(is this a PAID message, the job ID in it or '')"""
    name = command_name(text)
    if name == "/paid":
        rest = text.split()[1:]
        return True, rest[0].upper() if rest else ""
    m = _PAID.match(text.strip())
    return bool(m), (m.group(1) or "").upper() if m else ""


def customer_text(kind: str, record: dict | None, worker_name: str, **values) -> str:
    return _TEXTS[language.of_customer(record)][kind].format(worker=worker_name, **values)
