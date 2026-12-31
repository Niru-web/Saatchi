"""Which language a customer writes in, for messages that are sent by code and not by the AI model."""
import re

TAMIL, ENGLISH, TANGLISH = "tamil", "english", "tanglish"

_TAMIL_SCRIPT = re.compile(r"[\u0B80-\u0BFF]")
_WORDS = re.compile(r"[a-z]+")
# Common Tamil words in English letters. Words that are also English ("in", "man", "call") are left out.
_TANGLISH_WORDS = set("""
    vanakkam naan naa unga ungal enga engal enna ena epdi eppadi eppo epo evlo evalo yaar yen
    naalaiku nalaiku naalaikku nalaikku naalai nalai innaiku inniku innaikku indru ippo ipo apram appuram
    kaalai kaalaila kalaila maalai malai saayangalam manikku maniku mani neram naal
    venum vendum vendam venam venum irukku iruku irukka iruka irundhuchu illa illai aama ama seri sari
    panna pannanum pannunga pannuga pannalam panni mudiyuma mudiyum mudiyala mudiyathu mudiyadhu
    varanum varuma varuveengala varamudiyuma vaanga vanga varalam vara poga aagum agum aaguma
    sollunga solunga sollu kudunga thaan dhaan romba konjam velai veetla veedu veettuku
    indha intha andha antha adhu idhu athu ithu nandri anna akka oru rendu moonu naalu
""".split())


def detect(text: str) -> str | None:
    """The language of one message, or None when it does not show one (e.g. 'ok', '11 AM', an address)."""
    if _TAMIL_SCRIPT.search(text):
        return TAMIL
    words = _WORDS.findall(text.lower())
    if any(w in _TANGLISH_WORDS for w in words):
        return TANGLISH
    return ENGLISH if len(words) >= 4 else None


def of_customer(record: dict | None) -> str:
    """The language of the customer's newest message that shows one."""
    for turn in reversed((record or {}).get("turns", [])):
        if turn["role"] == "user":
            found = detect(turn["text"])
            if found:
                return found
    return TANGLISH
