"""Text normalisation for Arabic and English drug names.

Egyptian prescriptions mix Arabic script, Latin brand names, Arabic-Indic
digits and inconsistent spelling (أ/ا, ة/ه, ى/ي). Matching runs on a
normalised form; the original text is always kept for display.
"""

from __future__ import annotations

import difflib
import re
import unicodedata

ARABIC_DIACRITICS = re.compile(r"[\u0610-\u061A\u064B-\u065F\u0670\u06D6-\u06ED\u0640]")
ARABIC_INDIC = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
NON_WORD = re.compile(r"[^\w\u0600-\u06FF]+", re.UNICODE)
# a decimal separator between two digits must survive normalisation, otherwise
# "0.5 mg" becomes "0 5 mg" and the dose parser reads 5 mg
DECIMAL_SEP = re.compile(r"(?<=\d)[.,\u066b](?=\d)")
THOUSANDS_SEP = re.compile(r"(?<=\d)\u066c(?=\d)")
DECIMAL_MARK = "zq"
MULTISPACE = re.compile(r"\s+")

_AR_MAP = {
    "أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ٲ": "ا", "ٳ": "ا",
    "ى": "ي", "ئ": "ي", "ؤ": "و", "ة": "ه", "ﻩ": "ه",
    # Persian/Urdu variants that turn up in typed Arabic prescriptions
    "ک": "ك", "ی": "ي", "ھ": "ه", "ے": "ي", "ٹ": "ت",
}


def normalize(text: str) -> str:
    """Lowercase, strip diacritics, unify Arabic letter forms and digits."""
    if not text:
        return ""
    text = unicodedata.normalize("NFKC", text)
    text = text.translate(ARABIC_INDIC)
    text = ARABIC_DIACRITICS.sub("", text)
    text = "".join(_AR_MAP.get(ch, ch) for ch in text)
    text = text.replace("&", " و ").replace("+", " و ")
    text = THOUSANDS_SEP.sub("", text)
    text = DECIMAL_SEP.sub(DECIMAL_MARK, text)
    text = NON_WORD.sub(" ", text)
    text = text.replace(DECIMAL_MARK, ".")
    return MULTISPACE.sub(" ", text).strip().lower()


def tokens(text: str) -> list[str]:
    return normalize(text).split()


def similarity(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    return difflib.SequenceMatcher(None, a, b).ratio()


def is_arabic(text: str) -> bool:
    return any("\u0600" <= ch <= "\u06FF" for ch in text or "")
