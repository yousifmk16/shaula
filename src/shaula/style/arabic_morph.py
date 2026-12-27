"""Pure-Python Light10 Arabic morphological normalizer and glossary phrase matcher."""

from __future__ import annotations

import re

_DIACRITICS_RE = re.compile(r"[\u064B-\u0652\u0670\u0640]")
_ALEF_RE = re.compile(r"[أإآٱ]")
_AR_TOKEN_RE = re.compile(r"[\u0621-\u064A]+")

# Standard Light10 prefixes split so multi-letter prefixes run before single-letter ones
_MULTI_PREFIXES = ("وال", "بال", "كال", "فال", "ولل", "فلل", "لل", "ال")
_SINGLE_PREFIXES = ("و", "ف", "ب", "ك", "ل")
# Common inflectional suffixes for nouns/adjectives (dual, sound plurals, pronouns, gender)
_LIGHT10_SUFFIXES = (
    "تان",
    "تين",
    "هما",
    "ون",
    "ين",
    "ان",
    "ات",
    "ها",
    "هم",
    "هن",
    "كم",
    "كن",
    "نا",
    "تا",
    "تي",
    "يه",
    "يا",
    "ه",
    "ي",
    "ا",
)

# Stopwords ignored when checking multi-word glossary phrases
_AR_STOPWORDS = frozenset({"في", "من", "الي", "عن", "علي", "و", "او", "ال"})

# Common Arabic broken-plural stems mapped to canonical singular stems
_IRREGULAR_STEM_MAP: dict[str, str] = {
    "رؤساء": "رئيس",
    "اساقف": "اسقف",
    "سحر": "ساحر",
    "سحره": "ساحر",
    "قاده": "قائد",
    "قاد": "قائد",
    "تنانين": "تنين",
    "فرسان": "فارس",
    "ملوك": "ملك",
    "ذئاب": "ذئب",
    "جنود": "جند",
    "اجناد": "جند",
    "شياطين": "شيطان",
    "ارواح": "روح",
    "وحوش": "وحش",
    "عيون": "عين",
    "اعين": "عين",
    "سيوف": "سيف",
    "اسياف": "سيف",
    "خطايا": "خطيئ",
    "اباطر": "امبراطور",
    "اطفال": "طفل",
    "رجال": "رجل",
    "نجوم": "نجم",
    "اشباح": "شبح",
    "شيوخ": "شيخ",
    "ابناء": "ابن",
    "اخوه": "اخ",
    "اخوان": "اخ",
    "اصوات": "صوت",
}


def normalize_arabic(text: str) -> str:
    """Strip diacritics/tatweel and unify alef, ta-marbuta, and alef-maqsura forms."""
    out = _DIACRITICS_RE.sub("", text)
    out = _ALEF_RE.sub("ا", out)
    out = out.replace("ة", "ه").replace("ى", "ي")
    return out


def light10_stem(word: str) -> str:
    """Apply a conservative Light10-style stemmer to an Arabic word token."""
    stem = normalize_arabic(word.strip())
    if len(stem) <= 3:
        return stem

    if stem in _IRREGULAR_STEM_MAP:
        return _IRREGULAR_STEM_MAP[stem]

    matched_multi = False
    for pref in _MULTI_PREFIXES:
        if stem.startswith(pref) and len(stem) - len(pref) >= 3:
            stem = stem[len(pref) :]
            matched_multi = True
            break

    if stem in _IRREGULAR_STEM_MAP:
        return _IRREGULAR_STEM_MAP[stem]

    if not matched_multi:
        for pref in _SINGLE_PREFIXES:
            if stem.startswith(pref) and len(stem) - 1 >= 3:
                stem = stem[1:]
                break

    if stem in _IRREGULAR_STEM_MAP:
        return _IRREGULAR_STEM_MAP[stem]

    for suff in _LIGHT10_SUFFIXES:
        if stem.endswith(suff) and len(stem) - len(suff) >= 3:
            stem = stem[: -len(suff)]
            break

    # Handle feminine/nisba tail normalization (e.g. تنينه -> تنين, ارضيه -> ارض)
    if stem.endswith("ه") and len(stem) >= 4:
        stem = stem[:-1]
    if stem.endswith("ي") and len(stem) >= 4:
        stem = stem[:-1]
    return _IRREGULAR_STEM_MAP.get(stem, stem)


def phrase_matches_morphologically(term_ar: str, ar_text: str, *, window: int = 6) -> bool:
    """Return True if ``term_ar`` appears verbatim (normalized) or morphologically in ``ar_text``.

    Handles Arabic duals, sound plurals, definite articles, attached prepositions,
    and feminine/masculine inflection (e.g. ``العينان ثلاثيتا البياض`` matches
    ``بعينين ثلاثيتي البياض``; ``التنين الأرضي`` matches ``التنينة الأرضية``).
    """
    norm_term = normalize_arabic(term_ar).strip()
    norm_text = normalize_arabic(ar_text)
    if not norm_term:
        return True
    if norm_term in norm_text:
        return True

    term_tokens = [
        t for t in _AR_TOKEN_RE.findall(norm_term) if t not in _AR_STOPWORDS and len(t) >= 2
    ]
    if not term_tokens:
        return False
    term_stems = [light10_stem(t) for t in term_tokens]

    text_tokens = _AR_TOKEN_RE.findall(norm_text)
    if not text_tokens:
        return False
    text_stems = [light10_stem(t) for t in text_tokens]

    if len(term_stems) == 1:
        target = term_stems[0]
        return any(ts == target or (len(target) >= 3 and (ts.startswith(target) or target.startswith(ts))) for ts in text_stems)

    # Check if all required stems appear inside a tight sliding window
    required = len(term_stems)
    win = max(window, required + 2)
    for start in range(len(text_stems)):
        slice_stems = text_stems[start : start + win]
        hits = 0
        for target in term_stems:
            if any(
                ts == target
                or (len(target) >= 3 and (ts.startswith(target) or target.startswith(ts)))
                for ts in slice_stems
            ):
                hits += 1
        if hits == required:
            return True
    return False
