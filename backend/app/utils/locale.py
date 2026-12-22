import json
from pathlib import Path

_LOCALES_PATH = Path(__file__).parent.parent / "data" / "locales.json"
_DATA = json.loads(_LOCALES_PATH.read_text())

DEFAULT_LOCALE: str = _DATA["default"]

# Order is the order the UI language picker renders; keep it stable.
SUPPORTED_LOCALES: tuple[str, ...] = tuple(_DATA["supported"])

_SUPPORTED_LOCALE_SET = frozenset(SUPPORTED_LOCALES)

LANGUAGE_NAMES = {
    "en": "English",
    "zh-CN": "Simplified Chinese",
    "zh-TW": "Traditional Chinese",
    "ko": "Korean",
    "ja": "Japanese",
    "fr": "French",
    "de": "German",
    "it": "Italian",
}

_OWN_NAMES = {
    "zh-CN": "简体中文",
    "zh-TW": "繁體中文",
    "ko": "한국어",
    "ja": "日本語",
    "fr": "français",
    "de": "Deutsch",
    "it": "italiano",
}


def is_supported_locale(value: object) -> bool:
    return isinstance(value, str) and value in _SUPPORTED_LOCALE_SET


def language_name(locale: str | None) -> str:
    return LANGUAGE_NAMES.get(locale or "", LANGUAGE_NAMES[DEFAULT_LOCALE])


def answer_language(locale: str | None) -> str:
    """The language as a prompt asks for it. The own name and the ban on English keep a small
    model from slipping back into the language of the prompt."""
    name = language_name(locale)
    own_name = _OWN_NAMES.get(locale or "")
    return f"{name} ({own_name}), not in English" if own_name else name
