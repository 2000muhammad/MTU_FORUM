"""Uzbek alphabets used by the site and conversions between them.

Language codes:

* ``uz``       – current Latin alphabet (O‘zbekcha: o‘, g‘, sh, ch)
* ``uz-new``   – reformed Latin alphabet (Özbekça: ö, ğ, ş, ç)
* ``uz-cyrl``  – Cyrillic alphabet (Ўзбекча)

The reformed alphabet differs from the current one in exactly four letters,
so its texts are derived from the ``uz`` texts instead of being translated
a second time.
"""
import re

UZ_NEW = "uz-new"
SITE_LANGUAGES = ("ru", "uz", UZ_NEW, "uz-cyrl", "en")
LANGUAGE_LABELS = {
    "ru": "Русский",
    "uz": "O‘zbekcha",
    UZ_NEW: "Özbekça",
    "uz-cyrl": "Ўзбекча",
    "en": "English",
}

# Signs that mark o‘ / g‘ in the current alphabet. The right quote ’ (U+2019)
# is the glottal stop (ma’lumot) and is deliberately not in this list.
_OKINA = "‘ʻ'`"

# Foreign words that keep their spelling: "sh"/"ch" in them are not Uzbek letters.
_KEEP_WORDS = (
    "dashboard", "chrome", "chromium", "whatsapp", "push", "hash", "cache", "shell", "english",
    "refresh", "checkbox", "switch", "search", "share", "sharepoint", "flash", "bash", "ssh",
    "touch", "launch", "fetch", "patch", "batch", "schema", "sunrise", "chatgpt", "shift",
    "shortcut", "machine", "match", "watch", "show", "should", "which", "each", "such",
)
_PROTECTED = re.compile(
    r"https?://\S+"                      # links
    r"|[\w.+-]+@[\w-]+(?:\.[\w-]+)+"     # e-mail
    r"|\b[\w-]+(?:\.[\w-]+)*\.(?:org|com|net|uz|ru|io|dev|app|html|json|xlsx|py|js)\b"  # domains, files
    r"|(?<![\w/])/[\w./-]*[A-Za-z][\w./-]*"  # url paths such as /uz/login/
    r"|\{[^{}]*\}|<[^<>]*>|%\([^)]*\)[sd]"   # placeholders and tags
    r"|\b(?:" + "|".join(_KEEP_WORDS) + r")\b",
    flags=re.IGNORECASE,
)


def _latin_segment_to_new(text):
    # s'h (Is'hoq) is two separate letters, not "sh".
    text = re.sub(r"([Ss])['’‘ʻ]([Hh])", lambda m: m.group(1) + "\u0000" + m.group(2), text)
    text = re.sub(rf"O[{_OKINA}]", "Ö", text)
    text = re.sub(rf"o[{_OKINA}]", "ö", text)
    text = re.sub(rf"G[{_OKINA}]", "Ğ", text)
    text = re.sub(rf"g[{_OKINA}]", "ğ", text)
    text = re.sub(r"S[Hh]", "Ş", text).replace("sh", "ş")
    text = re.sub(r"C[Hh]", "Ç", text).replace("ch", "ç")
    return text.replace("\u0000", "")


def latin_to_new_latin(text):
    """Current Latin (o‘, g‘, sh, ch) -> reformed Latin (ö, ğ, ş, ç)."""
    text = str(text or "")
    result, position = [], 0
    for match in _PROTECTED.finditer(text):
        result.append(_latin_segment_to_new(text[position:match.start()]))
        result.append(match.group(0))
        position = match.end()
    result.append(_latin_segment_to_new(text[position:]))
    return "".join(result)


def new_latin_to_latin(text):
    """Reformed Latin -> current Latin."""
    pairs = (("Ö", "O‘"), ("ö", "o‘"), ("Ğ", "G‘"), ("ğ", "g‘"), ("Ş", "Sh"), ("ş", "sh"), ("Ç", "Ch"), ("ç", "ch"))
    text = str(text or "")
    for source, target in pairs:
        text = text.replace(source, target)
    return text


def latin_to_cyrillic(text):
    """Current Latin -> Cyrillic."""
    text = str(text or "")
    pairs = [
        ("O‘", "Ў"), ("O'", "Ў"), ("Oʻ", "Ў"), ("o‘", "ў"), ("o'", "ў"), ("oʻ", "ў"),
        ("G‘", "Ғ"), ("G'", "Ғ"), ("Gʻ", "Ғ"), ("g‘", "ғ"), ("g'", "ғ"), ("gʻ", "ғ"),
        ("Sh", "Ш"), ("SH", "Ш"), ("sh", "ш"), ("Ch", "Ч"), ("CH", "Ч"), ("ch", "ч"),
        ("Yo", "Ё"), ("yo", "ё"), ("Yu", "Ю"), ("yu", "ю"),
        ("Ya", "Я"), ("ya", "я"), ("Ng", "Нг"), ("ng", "нг"),
    ]
    for source, target in pairs:
        text = text.replace(source, target)
    table = str.maketrans(
        "ABDEFGHIJKLMNOPQRSTUVXYZabdefghijklmnopqrstuvxyz",
        "АБДЕФГҲИЖКЛМНОПҚРСТУВХЙЗабдефгҳижклмнопқрстувхйз",
    )
    return text.translate(table)


_CYRILLIC_TO_LATIN = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "ё": "yo", "ж": "j", "з": "z", "и": "i",
    "й": "y", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o", "п": "p", "р": "r", "с": "s",
    "т": "t", "у": "u", "ф": "f", "х": "x", "ч": "ch", "ш": "sh", "щ": "sh", "ъ": "’", "ы": "i",
    "ь": "", "э": "e", "ю": "yu", "я": "ya", "ў": "o‘", "ғ": "g‘", "қ": "q", "ҳ": "h",
}
_CYRILLIC_VOWELS = "аеёиоуэюяў"


def cyrillic_to_latin(text):
    """Cyrillic -> current Latin."""
    text = str(text or "")
    result = []
    for index, char in enumerate(text):
        lower = char.lower()
        previous = text[index - 1].lower() if index else ""
        if lower == "е":
            # "е" reads "ye" at the start of a word and after a vowel.
            latin = "ye" if not previous.isalpha() or previous in _CYRILLIC_VOWELS or previous in "ъь" else "e"
        elif lower == "ц":
            latin = "ts" if previous in _CYRILLIC_VOWELS else "s"
        elif lower in _CYRILLIC_TO_LATIN:
            latin = _CYRILLIC_TO_LATIN[lower]
        else:
            result.append(char)
            continue
        if char != lower and latin:
            following = text[index + 1] if index + 1 < len(text) else ""
            latin = latin.upper() if len(latin) > 1 and following.isupper() and following.isalpha() else latin[0].upper() + latin[1:]
        result.append(latin)
    return "".join(result)


def convert_uzbek(text, source, target):
    """Convert Uzbek text between ``uz``, ``uz-new`` and ``uz-cyrl``."""
    if source == target or not text:
        return text
    latin = {"uz": lambda value: value, UZ_NEW: new_latin_to_latin, "uz-cyrl": cyrillic_to_latin}[source](text)
    return {"uz": lambda value: value, UZ_NEW: latin_to_new_latin, "uz-cyrl": latin_to_cyrillic}[target](latin)


def derive_new_latin(mapping):
    """Copy of a ``{key: uz text}`` dictionary (nested values included) in the reformed alphabet."""
    if isinstance(mapping, dict):
        return {key: derive_new_latin(value) for key, value in mapping.items()}
    if isinstance(mapping, (list, tuple)):
        return type(mapping)(derive_new_latin(value) for value in mapping)
    return latin_to_new_latin(mapping) if isinstance(mapping, str) else mapping
