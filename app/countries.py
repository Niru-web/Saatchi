"""Where a worker works: the currency, the time zones and the way to write an amount of every country.

countries.json: {ISO code: [English name, currency, [time zones, the one with most people first]]}, from CLDR and the IANA time zone list.
A worker without a country is from before there were others, so from India.
"""
import json
import re
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo, available_timezones

INDIA = "IN"
ALL = json.loads((Path(__file__).parent / "countries.json").read_text(encoding="utf-8"))
SYMBOLS = {"USD": "$", "EUR": "€", "GBP": "£"}  # the others are written with their code, which nobody can mix up: "AED 120"

# Understood in an answer, but not used in messages: many countries write the same
_WRITTEN = {**dict.fromkeys("CAD AUD NZD SGD HKD TWD MXN ARS CLP COP JMD TTD BBD BSD BZD FJD NAD".split(), "$"), "JPY": "¥", "CNY": "¥", "BRL": "R$", "ZAR": "R",
            "MYR": "RM", "LKR": "Rs.", "PKR": "Rs.", "NPR": "Rs.", "MUR": "Rs.", "PHP": "₱", "KRW": "₩", "VND": "₫", "NGN": "₦", "ILS": "₪", "TRY": "₺", "UAH": "₴"}

# What people write, besides the names in the list. In small letters
_ALSO = {
    "uk": "GB", "england": "GB", "scotland": "GB", "wales": "GB", "northern ireland": "GB", "great britain": "GB", "britain": "GB",
    "usa": "US", "us": "US", "america": "US", "united states of america": "US", "uae": "AE", "dubai": "AE", "abu dhabi": "AE", "emirates": "AE",
    "saudi": "SA", "ksa": "SA", "korea": "KR", "turkey": "TR", "turkiye": "TR", "holland": "NL", "czech republic": "CZ", "ivory coast": "CI",
    "burma": "MM", "myanmar": "MM", "hong kong": "HK", "macau": "MO", "bharat": "IN", "ceylon": "LK", "congo": "CD", "drc": "CD", "palestine": "PS",
}
# Old names that browsers still send
OLD_ZONES = {"Asia/Calcutta": "Asia/Kolkata", "Asia/Katmandu": "Asia/Kathmandu", "Asia/Saigon": "Asia/Ho_Chi_Minh", "Asia/Rangoon": "Asia/Yangon",
              "Asia/Dacca": "Asia/Dhaka", "Europe/Kiev": "Europe/Kyiv", "America/Buenos_Aires": "America/Argentina/Buenos_Aires",
              "America/Indianapolis": "America/Indiana/Indianapolis", "America/Louisville": "America/Kentucky/Louisville", "America/Godthab": "America/Nuuk",
              "Atlantic/Faeroe": "Atlantic/Faroe", "Pacific/Truk": "Pacific/Chuuk", "Pacific/Ponape": "Pacific/Pohnpei", "Africa/Asmera": "Africa/Asmara"}


def name(country: str) -> str:
    return ALL[country][0]


def currency(country: str) -> str:
    return ALL[country][1]


def find(text: str) -> str | None:
    """'UK', 'united kingdom' or 'GB' -> 'GB'"""
    plain = re.sub(r"[^\w ]", "", " ".join(str(text).replace("&", "and").split())).strip().lower()
    plain = plain.removeprefix("the ")
    by_name = {re.sub(r"[^\w ]", "", n.replace("&", "and")).lower(): code for code, (n, *_) in ALL.items()}
    return _ALSO.get(plain) or by_name.get(plain) or (text.strip() if text.strip() in ALL else None)


def zone_of(country: str, zone: str) -> str | None:
    """The zone when it belongs to this country."""
    zone = OLD_ZONES.get(zone, zone)
    return zone if zone in ALL[country][2] else None


@lru_cache(maxsize=1000)
def _clocks(country: str, year: int) -> tuple[str, ...]:
    known, seen = available_timezones(), {}
    for zone in ALL[country][2]:
        if zone in known:
            clock = tuple(datetime(year, month, 15, tzinfo=ZoneInfo(zone)).utcoffset() for month in (1, 3, 5, 7, 9, 11))
            seen.setdefault(clock, zone)
    return tuple(seen.values())


def zones(country: str) -> list[str]:
    """One time zone for each different clock in the country: for the US New York, Chicago, Denver, Phoenix, Los Angeles..."""
    return list(_clocks(country, datetime.now().year))


def city(zone: str) -> str:
    """'America/New_York' -> 'New York'"""
    return zone.rpartition("/")[2].replace("_", " ")


def money(country: str, amount, short: bool = False) -> str:
    """'Rs. 700', or short '₹700'. In other countries '£45' or 'AED 120'."""
    if country == INDIA:
        return f"₹{amount}" if short else f"Rs. {amount}"
    return f"{mark(country)}{amount}"


def mark(country: str) -> str:
    """What stands before an amount."""
    if country == INDIA:
        return "Rs. "
    code = currency(country)
    return SYMBOLS.get(code, f"{code} ")


def marks(country: str) -> list[str]:
    """How people there write their currency, the longest first."""
    code = currency(country)
    return sorted(filter(None, {code, SYMBOLS.get(code) or _WRITTEN.get(code), {"USD": "US$", "AED": "Dhs"}.get(code)}), key=lambda m: (-len(m), m))


def without_mark(country: str, text: str) -> str:
    """'Tap repair - £45.00' -> 'Tap repair - 45': only the country's own currency is taken away, never another one."""
    if country != INDIA:
        for m in marks(country):  # "R 450", but not the R of "Repair"
            text = re.sub(("(?<![A-Za-z])" if m[0].isalpha() else "") + re.escape(m) + ("(?![A-Za-z])" if m[-1].isalpha() else ""), " ", text, flags=re.IGNORECASE)
        text = re.sub(r"(?<=\d)[.,]00(?!\d)", "", text)
    return text
