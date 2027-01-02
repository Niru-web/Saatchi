"""Tamil and Hindi letters written in English letters: "குமார்" -> "Kumar", "राजकुमार" -> "Rajkumar".

For the sign-up form: invoices, links and the worker's alerts need English letters, but nobody has to type them. It is done by sound
and without the AI model, so a spelling can differ from what the person uses. They see the result and can change it before sending.
"""
import re
import unicodedata

_TA = dict(zip("கஙசஞடணதநபமயரலவழளறனஜஷஸஹஶ", "k n s n t n th n p m y r l v zh l r n j sh s h sh".split()))
_TA_VOWELS = dict(zip("அஆஇஈஉஊஎஏஐஒஓஔ", "a a i i u u e e ai o o au".split()))
_TA_SIGNS = dict(zip("ாிீுூெேைொோௌ", "a i i u u e e ai o o au".split()))
_TA_NASAL = set("ஙஞணநமன")

_HI = dict(zip("कखगघङचछजझञटठडढणतथदधनपफबभमयरलवशषसहळ",
               "k kh g gh n ch chh j jh n t th d dh n t th d dh n p ph b bh m y r l v sh sh s h l".split()))
_HI_DOT = {"क": "q", "ख": "kh", "ग": "g", "ज": "z", "ड": "r", "ढ": "rh", "फ": "f"}
_HI_VOWELS = dict(zip("अआइईउऊऋएऐओऔऑऍ", "a a i i u u ri e ai o au o e".split()))
_HI_SIGNS = dict(zip("ािीुूृेैोौॉॅ", "a i i u u ri e ai o au o e".split()))


_PLACES = {  # written as on signs, so that the search on /find knows them
    "தாம்பரம்": "Tambaram", "குரோம்பேட்டை": "Chromepet", "அடையாறு": "Adyar", "அடையார்": "Adyar", "கிண்டி": "Guindy", "வேளச்சேரி": "Velachery",
    "பல்லாவரம்": "Pallavaram", "போரூர்": "Porur", "சென்னை": "Chennai", "மதுரை": "Madurai", "கோயம்புத்தூர்": "Coimbatore", "கோவை": "Coimbatore",
    "திருச்சி": "Trichy", "சேலம்": "Salem", "மயிலாப்பூர்": "Mylapore", "ஆவடி": "Avadi", "அம்பத்தூர்": "Ambattur",
    "दिल्ली": "Delhi", "मुंबई": "Mumbai", "बेंगलुरु": "Bengaluru",
}


def _tamil(word: str) -> str:
    out, last, open_ = "", "", False  # last: the consonant before, open_: a vowel stands before this letter
    for i, c in enumerate(word):
        after = word[i + 1:i + 2]
        if c in _TA_VOWELS:
            out, last, open_ = out + _TA_VOWELS[c], "", True
        elif c in _TA_SIGNS:
            out, open_ = out + _TA_SIGNS[c], True
        elif c == "ஃ":
            last = c
        elif c in _TA:
            sound, soft = _TA[c], last in _TA_NASAL and not open_
            double = last == c and not open_
            if c == "ப":
                sound = "f" if last == "ஃ" else "b" if soft else "p"
            elif c == "க":
                sound = "g" if soft or open_ and after != "்" else "k"
            elif c == "ட":
                sound = "d" if soft or open_ and after != "்" else "t"
            elif c == "ச":
                sound = "j" if soft else "h" if double else "c" if word[i + 1:i + 3] == "்ச" else "s"
            elif c == "த":
                sound = "h" if double else "t" if word[i + 1:i + 3] == "்த" else "th"
            elif c == "ற":
                sound = "r" if double else "t" if word[i + 1:i + 3] == "்ற" else "dr" if soft else "r"
            out += sound + "a" * (after != "்" and after not in _TA_SIGNS)
            last, open_ = c, after != "்" and after not in _TA_SIGNS
        elif c != "்":
            return word  # another script in between
    return out


def _hindi(word: str) -> str:
    units = []  # [consonant, vowel], "" for none. A vowel "-" is the silent or spoken "a" that is not written
    for c in word:
        if c in _HI:
            units.append([_HI[c], "-", c])
        elif c == "़" and units:
            units[-1][0] = _HI_DOT.get(units[-1][2], units[-1][0])
        elif c in _HI_VOWELS:
            units.append(["", _HI_VOWELS[c], c])
        elif c in _HI_SIGNS and units:
            units[-1][1] = _HI_SIGNS[c]
        elif c == "्" and units:
            units[-1][1] = ""
        elif c in "ंँ":
            units.append(["n", "", c])
        elif c != "ः":
            return word
    for i in range(len(units) - 1, -1, -1):
        if units[i][1] == "-":
            spoken_before = i > 0 and units[i - 1][1] != ""
            spoken_after = i + 1 < len(units) and units[i + 1][0] and units[i + 1][1] not in ("", "-")
            silent = i > 0 and (i + 1 == len(units) or spoken_before and spoken_after)
            units[i][1] = "" if silent else "a"
    return re.sub(r"n(?=[pbm])", "m", "".join(c + v for c, v, _ in units))


_LATIN = str.maketrans({"ß": "ss", "æ": "ae", "Æ": "Ae", "ø": "o", "Ø": "O", "œ": "oe", "Œ": "Oe", "ł": "l", "Ł": "L", "đ": "d", "Đ": "D", "ı": "i", "ð": "d", "þ": "th",
                         "’": "'", "‘": "'", "–": "-", "—": "-"})


def latin(text: str) -> str:
    """Words in other letters are left as they are."""
    def change(found: re.Match) -> str:
        word = found[0]
        if word in _PLACES:
            return _PLACES[word]
        new = (_tamil if "\u0b80" <= word[0] <= "\u0bff" else _hindi)(word)
        return word if new == word else new[:1].upper() + new[1:]
    text = unicodedata.normalize("NFD", text.translate(_LATIN))
    text = re.sub(r"(?<=[A-Za-z])[\u0300-\u036f]+", "", text)  # "José" -> "Jose"
    return re.sub(r"[\u0b80-\u0bff]+|[\u0900-\u0963\u0970-\u097f]+", change, unicodedata.normalize("NFC", text))
