"""Clear requests about all of a customer's bookings: "What are my bookings?" and "Cancel all my bookings".

They are recognised and answered by code from the calendar, without the AI model. A message counts only when it has no
other word in it ("do not cancel all", "cancel all except Friday"); every other message goes to the model, which has
tools that do the same (tools.py).
"""
import re

LIST, CANCEL_ALL = "list_bookings", "cancel_all_bookings"  # also the names of the tools

_BOOKING = set("""
    booking bookings bookings-a booking-a bookinga bookingsa appointment appointments
    புக்கிங் புக்கிங்கள் புக்கிங்குகள் புக்கிங்கை புக்கிங்களை புக்கிங்குகளை புக்கிங்ஸ் முன்பதிவு முன்பதிவுகள் முன்பதிவுகளை
    बुकिंग बुकिंग्स बुकिंगें
""".split())
_ALL = set("""
    all everything both ella ellaa ellam ellaam ellame ellathaiyum ellaathaiyum ellathayum rendu rendum rendaiyum saari saare sabhi sab
    எல்லா எல்லாம் எல்லாமே எல்லாவற்றையும் எல்லாத்தையும் அனைத்து அனைத்தையும் இரண்டையும் ரெண்டையும் सभी सारी सारे सब दोनों
""".split())
_CANCEL = {"cancel", "ரத்து", "கேன்சல்", "रद्द", "कैंसिल", "कैंसल", "radd"}
_CANCEL_FILL = set("""
    my the of them upcoming please pls i want to en ennoda enoda pannunga pannu pannidunga panna pannanum venum
    என் என்னுடைய எனது செய் செய்யுங்கள் செய்யவும் பண்ணுங்க பண்ணு பண்ணிடுங்க தயவுசெய்து
    मेरी मेरे मेरा कर करो करें कीजिए दो दीजिए कृपया को meri mere kar karo do dijiye kardo
""".split())
_ASK = set("""
    my what which show list any have when en ennoda enoda enna ena eppo irukka iruka ethana kaattunga kaatunga sollunga
    என் என்னுடைய எனது என்ன எவை எப்போது எப்போ இருக்கா இருக்கிறதா உள்ளதா உள்ளன காட்டு காட்டுங்கள் காட்டுங்க சொல்லுங்கள் சொல்லுங்க
    मेरी मेरे मेरा क्या कौन कब दिखाओ दिखाइए दिखाएं बताओ बताइए meri kya kab dikhao batao
""".split())
_ASK_FILL = set("""
    are is do i me the all upcoming current now please pls tell see give got of there irukku iruku ella ellam
    எல்லா அனைத்து இருக்கு உள்ளது எனக்கு है हैं सी सभी सारी कोई मुझे की hai hain sabhi saari
""".split())


def parse(message: str) -> str | None:
    """LIST, CANCEL_ALL, or None for the AI model."""
    words = re.sub(r"[.,!?।:;\"']", " ", message.lower()).split()
    found = set(words)
    if not words or len(words) > 12:
        return None
    if "?" not in message and found & _CANCEL and found & _ALL and not found - _CANCEL - _ALL - _BOOKING - _CANCEL_FILL:
        return CANCEL_ALL
    if found & _BOOKING and found & _ASK and not found - _BOOKING - _ASK - _ASK_FILL:
        return LIST
    return None
