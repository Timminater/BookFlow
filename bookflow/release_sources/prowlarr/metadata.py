"""Conservative book metadata detection for Prowlarr results."""

from __future__ import annotations

import json
import re
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Set

# Common ebook formats in priority order
EBOOK_FORMATS = [
    "epub",
    "mobi",
    "azw3",
    "azw",
    "pdf",
    "cbz",
    "cbr",
    "fb2",
    "djvu",
    "lit",
    "pdb",
    "txt",
]

# Common audiobook formats
AUDIOBOOK_FORMATS = ["m4b", "mp3", "m4a", "flac", "ogg", "wma", "aac", "wav", "opus"]

# Combined list for format detection (audiobook formats first for priority)
ALL_BOOK_FORMATS = AUDIOBOOK_FORMATS + EBOOK_FORMATS

# Map 3-char MAM language codes to 2-char ISO codes used by frontend color maps
MAM_LANGUAGE_MAP = {
    "eng": "en",
    "ita": "it",
    "spa": "es",
    "fra": "fr",
    "fre": "fr",
    "ger": "de",
    "deu": "de",
    "por": "pt",
    "rus": "ru",
    "jpn": "ja",
    "jap": "ja",
    "chi": "zh",
    "zho": "zh",
    "dut": "nl",
    "nld": "nl",
    "swe": "sv",
    "nor": "no",
    "dan": "da",
    "fin": "fi",
    "pol": "pl",
    "cze": "cs",
    "ces": "cs",
    "hun": "hu",
    "kor": "ko",
    "ara": "ar",
    "heb": "he",
    "tur": "tr",
    "gre": "el",
    "ell": "el",
    "hin": "hi",
    "tha": "th",
    "vie": "vi",
    "ind": "id",
    "ukr": "uk",
    "rom": "ro",
    "ron": "ro",
    "bul": "bg",
    "cat": "ca",
    "hrv": "hr",
    "slv": "sl",
    "srp": "sr",
}

LANGUAGE_FIELDS = {"language", "lang", "booklanguage", "languages"}
FORMAT_FIELDS = {"format", "bookformat", "filetype", "extension", "formats"}
_MIME_TYPES = {"application/epub+zip": "epub", "application/pdf": "pdf"}
_TITLE_GROUP = re.compile(r"\[([^\[\]]{1,60})\]|\(([^()]{1,60})\)|\{([^{}]{1,60})\}")
# Require an explicit release suffix. Words in the book's actual title (e.g.
# "De taal van Nederland" or "Building EPUB readers") are not metadata.
_FORMAT_SUFFIX = re.compile(r"[\s._,/+|-](" + "|".join(ALL_BOOK_FORMATS) + r")$", re.IGNORECASE)
_LANGUAGE_SUFFIX = re.compile(r"[\s._-](NL|DUT|NLD|ENG)$", re.IGNORECASE)
_SCENE_LANGUAGE = re.compile(r"[._](dutch|nederlands|english)-[a-z0-9]+$", re.IGNORECASE)
_EBOOK_LANGUAGES = {"nl", "nld", "dut", "dutch", "nederlands", "eng", "english"}


@cache
def _language_names() -> dict[str, str]:
    names = {**MAM_LANGUAGE_MAP, "nederlands": "nl", "engels": "en", "deutsch": "de"}
    path = Path(__file__).resolve().parents[3] / "data" / "book-languages.json"
    for entry in json.loads(path.read_text(encoding="utf-8")):
        code = entry["code"]
        names[code.casefold()] = code
        names[entry["language"].casefold()] = code
    return names


def _language(value: str) -> str | None:
    key = value.strip().casefold()
    # Only reduce known locale suffixes, so e.g. NL-EN stays ambiguous.
    if key in {"nl-nl", "nl-be", "nl_nl", "nl_be", "en-us", "en-gb", "en_us", "en_gb"}:
        return key[:2]
    return _language_names().get(key)


def _format(value: str) -> str | None:
    key = value.strip().casefold().removeprefix(".")
    return key if key in ALL_BOOK_FORMATS else _MIME_TYPES.get(key)


def _field_values(result: dict[str, Any], keys: set[str]) -> list[str]:
    fields = []
    for container in (result, result.get("torznabAttrs")):
        if not isinstance(container, dict):
            continue
        for key, raw in container.items():
            if not isinstance(key, str) or key.casefold() not in keys:
                continue
            values = raw if isinstance(raw, list) else [raw]
            for value in values:
                if not isinstance(value, str) or not value.strip():
                    continue
                if value.strip().casefold() in _MIME_TYPES:
                    fields.append(value)
                else:
                    fields.extend(re.split(r"[,/;|+]", value))
    return fields


def _single(values: Set[str | None], origin: str) -> tuple[str | None, str]:
    if len(values) > 1:
        return None, "conflict"
    if values and None not in values:
        return next(iter(values)), origin
    return None, "unknown"


def _title_hints(title: str) -> tuple[set[str | None], set[str | None]]:
    languages: set[str | None] = set()
    formats: set[str | None] = set()
    for match in _TITLE_GROUP.finditer(title):
        group = match[0][1:-1].strip()
        tokens = [token for token in re.split(r"[\s,/+|]+", group) if token.casefold() != "ebook"]
        # Discard prose such as "(De en het)" or "[PDF manual]".
        if not all(_language(token) or _format(token) for token in tokens):
            continue
        for token in tokens:
            if fmt := _format(token):
                formats.add(fmt)
            elif lang := _language(token):
                languages.add(lang)

    # Read a contiguous run of tags beside "ebook" in release names, e.g.
    # "Ebook Dutch NL EPUB ..." and "...RETAiL.ePub.eBOOK-GROUP". The
    # marker alone does not establish a format, nor does a scene language tag.
    words = re.split(r"[\s._,/+|-]+", title.casefold())
    for index, word in enumerate(words):
        if word != "ebook":
            continue
        for side in (words[max(0, index - 4) : index][::-1], words[index + 1 : index + 5]):
            for token in side:
                if token in _EBOOK_LANGUAGES:
                    languages.add(_language(token))
                elif token in ALL_BOOK_FORMATS:
                    formats.add(token)
                else:
                    break
    if scene := _SCENE_LANGUAGE.search(title):
        languages.add(_language(scene[1]))

    # Allow either order, e.g. "Demo.epub [NL]" and "Demo [NL] EPUB".
    # Remove groups only at the end so a bracket never joins two words.
    remaining = title.rstrip()
    for _ in range(8):
        if remaining.endswith(("]", "}", ")")):
            opening = {"]": "[", "}": "{", ")": "("}[remaining[-1]]
            index = remaining.rfind(opening, max(0, len(remaining) - 62))
            if index < 0:
                break
            remaining = remaining[:index].rstrip()
        elif suffix := _FORMAT_SUFFIX.search(remaining):
            # "Lit" and "Opus" are ordinary words. Only treat these as
            # formats when bracketed or written as a filename extension.
            if suffix[1].casefold() in {"lit", "opus"} and not suffix[0].startswith("."):
                break
            formats.add(_format(suffix[1]))
            remaining = remaining[: suffix.start()].rstrip()
        elif formats and (lang_match := _LANGUAGE_SUFFIX.search(remaining)):
            languages.add(_language(lang_match[1]))
            break
        else:
            break
    return languages, formats


def detect_book_metadata(
    result: dict[str, Any], *, mam: bool
) -> tuple[str | None, str, str | None, str, list[str]]:
    """Prefer explicit indexer fields, then the MAM convention, then title hints."""
    title = str(result.get("title") or "")
    langs = {_language(value) for value in _field_values(result, LANGUAGE_FIELDS)}
    formats = {_format(value) for value in _field_values(result, FORMAT_FIELDS)}
    language_origin = format_origin = "field"
    mam_formats: list[str] = []
    if mam:
        for group in re.findall(r"\[([^\[\]]{1,100})\]", title):
            before, slash, after = group.partition("/")
            code = MAM_LANGUAGE_MAP.get(before.strip().casefold())
            if not slash or not code:
                continue
            if not langs:
                langs, language_origin = {code}, "mam"
            mam_formats = list(
                dict.fromkeys(
                    token
                    for token in re.findall(r"[a-z0-9]+", after.casefold())
                    if token in ALL_BOOK_FORMATS
                )
            )
            if mam_formats and not formats:
                formats.update(mam_formats)
                format_origin = "mam"
            break

    if not langs or not formats:
        lang_hints, format_hints = _title_hints(title)
        if not langs:
            langs, language_origin = lang_hints, "title"
        if not formats:
            formats, format_origin = format_hints, "title"

    lang, lang_source = _single(langs, language_origin)
    fmt, fmt_source = _single(formats, format_origin)
    display = mam_formats if format_origin == "mam" else [fmt] if fmt else []
    return lang, lang_source, fmt, fmt_source, display
