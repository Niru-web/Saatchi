"""Phone number normalisation. Every customer is keyed by an E.164 number, e.g. +919876543210."""
import re


def normalize_phone(raw: str, default_country_code: str = "91") -> str:
    """Turn 'whatsapp:+91 98765 43210', '098765-43210' or '9876543210' into '+919876543210'."""
    if not raw:
        raise ValueError("Empty phone number")
    text = raw.strip().lower().replace("whatsapp:", "")
    has_plus = text.startswith("+")
    digits = re.sub(r"\D", "", text)
    if has_plus:
        number = digits
    elif digits.startswith("00"):
        number = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        number = default_country_code + digits[1:]
    elif len(digits) == 10:
        number = default_country_code + digits
    else:
        number = digits
    if not 8 <= len(number) <= 15:
        raise ValueError(f"Not a valid phone number: {raw}")
    return "+" + number
