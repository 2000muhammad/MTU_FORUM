"""Automatic translation of dashboard quotes into every site language.

The three Uzbek alphabets are converted locally (no network). Russian, Uzbek
and English are translated with the MyMemory service that the dashboard
already uses for API Ninjas quotes.
"""
import hashlib
from html import unescape

import requests
from django.core.cache import cache

from .uz_alphabet import SITE_LANGUAGES, UZ_NEW, convert_uzbek

UZBEK_VARIANTS = ("uz", UZ_NEW, "uz-cyrl")
# One representative per real language; the Uzbek one is the current Latin alphabet.
BASE_LANGUAGES = ("ru", "uz", "en")
TRANSLATION_URL = "https://api.mymemory.translated.net/get"


class TranslationError(Exception):
    pass


def translate_text(text, source, target, timeout=6):
    """Translate between ru / uz / en. Raises TranslationError when the service fails."""
    text = str(text or "").strip()
    if not text or source == target:
        return text
    cache_key = "site-translation:v1:{}:{}:{}".format(
        source, target, hashlib.sha256(text.encode("utf-8")).hexdigest()
    )
    cached = cache.get(cache_key)
    if cached:
        return cached
    try:
        response = requests.get(
            TRANSLATION_URL,
            params={"q": text[:480], "langpair": f"{source}|{target}"},
            timeout=timeout,
        )
        response.raise_for_status()
        translated = str(response.json().get("responseData", {}).get("translatedText") or "").strip()
    except (requests.RequestException, ValueError, TypeError, AttributeError) as exc:
        raise TranslationError(str(exc)) from exc
    translated = unescape(unescape(translated))
    if not translated or translated.upper().startswith(("MYMEMORY WARNING", "QUERY LENGTH LIMIT")):
        raise TranslationError("Translation service returned no usable text.")
    cache.set(cache_key, translated, 60 * 60 * 24 * 30)
    return translated


def _fill_uzbek_variants(values, overwrite_from=None):
    """Derive the missing Uzbek alphabets from the one that is filled in."""
    source = overwrite_from if overwrite_from in UZBEK_VARIANTS and values.get(overwrite_from) else None
    source = source or next((code for code in UZBEK_VARIANTS if values.get(code)), None)
    if not source:
        return
    for code in UZBEK_VARIANTS:
        if code != source and (overwrite_from or not values.get(code)):
            values[code] = convert_uzbek(values[source], source, code)


def complete_translations(values, overwrite_from=None):
    """Fill the empty languages of ``{language: text}``.

    With ``overwrite_from`` every other language is re-translated from that one.
    Returns ``(values, failed_languages)``; a failed language keeps its old text.
    """
    values = {code: str(values.get(code) or "").strip() for code in SITE_LANGUAGES}
    failed = []
    if overwrite_from and not values.get(overwrite_from):
        overwrite_from = None
    if overwrite_from in UZBEK_VARIANTS:
        _fill_uzbek_variants(values, overwrite_from)
        base_source = "uz"
    else:
        _fill_uzbek_variants(values)
        base_source = overwrite_from or next((code for code in BASE_LANGUAGES if values.get(code)), None)
    if not base_source:
        return values, failed
    for target in BASE_LANGUAGES:
        if target == base_source or (values.get(target) and not overwrite_from):
            continue
        try:
            values[target] = translate_text(values[base_source], base_source, target)
        except TranslationError:
            failed.append(target)
    if overwrite_from and "uz" not in failed and overwrite_from not in UZBEK_VARIANTS:
        _fill_uzbek_variants(values, "uz")
    else:
        _fill_uzbek_variants(values)
    # Report a failed Uzbek translation for each of its alphabets.
    missing = []
    for code in failed:
        missing.extend(UZBEK_VARIANTS if code == "uz" else [code])
    return values, missing


def autotranslate_quote(quote, overwrite_from=None):
    """Complete the texts and authors of a DashboardQuote. Returns the languages left empty."""
    texts, failed = complete_translations(
        {code: quote.get_text(code) for code in SITE_LANGUAGES}, overwrite_from
    )
    authors, _ = complete_translations(
        {code: quote.get_author(code) for code in SITE_LANGUAGES}, overwrite_from
    )
    changed = []
    for code in SITE_LANGUAGES:
        for prefix, values, limit in (("text", texts, 500), ("author", authors, 180)):
            field = quote.field_name(prefix, code)
            value = values[code][:limit]
            if getattr(quote, field) != value:
                setattr(quote, field, value)
                changed.append(field)
    if changed:
        quote.save(update_fields=changed)
    return failed
