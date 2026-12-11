"""The languages the user speaks and reads (``languages`` in config.toml / the settings window).

One list drives what depends on language:

- speech recognition picks among these languages only (one language: that one, forced; several: switching
  between them inside a sentence still works) - :func:`asr`;
- the language AirVibe writes and speaks in (``ui_lang``) is one of them; the settings window offers only these;

Codes: ``zh`` is Simplified Chinese (the code ``ui_lang`` always had), ``zh-Hant`` Traditional Chinese, the
rest ISO 639-1. Every language listed is recognised by Qwen3-ASR (the default engine; its package's
SUPPORTED_LANGUAGES) and by Whisper; Fun-ASR-Nano knows zh / en / ja and SenseVoice zh / en / ja / ko (and
Cantonese), so the window marks the languages the chosen engine does not recognise. Unset: the system's
display language and English; an existing install is moved once to zh, ja, en, the set its speech engine was
limited to until now (:func:`migrate`).
"""

from __future__ import annotations

import json
import locale
import sys
from pathlib import Path

# code, its own name (the settings window), its English name (prompts), the speech engines' code
LANGUAGES = (
    ("zh", "中文（简体）", "Simplified Chinese", "zh"),
    ("zh-Hant", "中文（繁體）", "Traditional Chinese", "zh"),
    ("ja", "日本語", "Japanese", "ja"),
    ("en", "English", "English", "en"),
    ("ko", "한국어", "Korean", "ko"),
    ("es", "Español", "Spanish", "es"),
    ("fr", "Français", "French", "fr"),
    ("de", "Deutsch", "German", "de"),
    ("pt", "Português", "Portuguese", "pt"),
    ("ru", "Русский", "Russian", "ru"),
    ("ar", "العربية", "Arabic", "ar"),
    ("hi", "हिन्दी", "Hindi", "hi"),
    ("id", "Bahasa Indonesia", "Indonesian", "id"),
    ("vi", "Tiếng Việt", "Vietnamese", "vi"),
    ("th", "ไทย", "Thai", "th"),
    ("it", "Italiano", "Italian", "it"),
    ("tr", "Türkçe", "Turkish", "tr"),
)
CODES = tuple(c for c, *_ in LANGUAGES)
NATIVE = {c: n for c, n, _, _ in LANGUAGES}
ENGLISH = {c: e for c, _, e, _ in LANGUAGES}
ISO = {c: i for c, _, _, i in LANGUAGES}
UI_LANGS = ("zh", "zh-Hant", "ja", "en")  # the app's own words (app/src/i18n)


def ui_from_locale(locale: str) -> str:
    """A locale ("zh-CN", "zh_TW", "ja-JP", "en-US") as one of UI_LANGS; "" for any other language (the app's
    i18n.fromLocale, same rule)."""
    lo = str(locale or "").replace("_", "-").lower()
    if lo.startswith(("zh-hant", "zh-tw", "zh-hk", "zh-mo")):
        return "zh-Hant"
    for code in ("zh", "ja", "en"):
        if lo.startswith(code):
            return code
    return ""


def system_ui_lang() -> str:
    """The system's display language as a UI language, English when it is none of them."""
    from .install_report import system_language

    return ui_from_locale(system_language()) or "en"
LEGACY = ("zh", "ja", "en")  # what every speech engine was limited to before this setting

_ALL = frozenset(ISO.values())
# the languages each speech engine recognises, as the engines' codes
ENGINE_LANGS = {
    "qwen3_asr_gpu": _ALL, "qwen3_asr": _ALL, "whisper": _ALL,
    "funasr_nano_gpu": frozenset({"zh", "en", "ja"}), "funasr_nano": frozenset({"zh", "en", "ja"}),
    "sense_voice": frozenset({"zh", "en", "ja", "ko"}),
}


def _code(tag: str) -> str:
    """A locale or language tag ('zh_CN', 'zh-TW', 'ja-JP', 'Japanese_Japan') as one of :data:`CODES`; ''."""
    t = (tag or "").replace("_", "-").split(".")[0].lower()
    if t.startswith("zh"):
        return "zh-Hant" if any(x in t for x in ("-tw", "-hk", "-mo", "hant")) else "zh"
    if t.startswith("chinese"):
        return "zh-Hant" if "taiwan" in t or "hong" in t else "zh"
    head = t.split("-")[0]
    if head in ISO:
        return head
    by_name = {e.lower(): c for c, e in ENGLISH.items() if c != "zh-Hant"}
    return by_name.get(head, "")


def system_language() -> str:
    """The display language of this computer as a code, '' when it is not one of :data:`CODES`."""
    if sys.platform == "win32":
        try:
            import ctypes

            lcid = ctypes.windll.kernel32.GetUserDefaultUILanguage()
            code = _code(locale.windows_locale.get(lcid, ""))
            if code:
                return code
        except Exception:  # noqa: BLE001, S110 - fall back to the locale
            pass
    try:
        return _code(locale.getlocale()[0] or "")
    except ValueError:
        return ""


def default() -> list[str]:
    """Unset: the system's display language, and English."""
    return list(dict.fromkeys(c for c in (system_language(), "en") if c))


def clean(value) -> list[str]:
    """Known codes in :data:`CODES` order, each once; [] when none."""
    items = [value] if isinstance(value, str) else list(value or [])
    want = {_code(str(x)) if str(x) not in CODES else str(x) for x in items}
    return [c for c in CODES if c in want]


def chosen(cfg) -> list[str]:
    """The languages in use: the configured ones, else :func:`default`. Never empty."""
    return clean(getattr(cfg, "languages", None)) or default()


def asr(cfg) -> tuple[str, ...]:
    """The speech engines' codes for the chosen languages (zh and zh-Hant are both "zh")."""
    return tuple(dict.fromkeys(ISO[c] for c in chosen(cfg)))




def migrate(data_dir: Path) -> list[str] | None:
    """Once, for an install made before this setting: keep what it did. Its speech engine was limited to zh, ja and
    en and its language setting was one of them, so ``languages`` is saved as zh, ja, en (and nothing else changes).
    A new install (no config.toml, no settings.json) or one that already has ``languages`` is left alone.
    Returns the saved list, or None."""
    from . import settings

    data_dir = Path(data_dir)
    saved = settings.read(data_dir)
    toml = data_dir / "config.toml"
    if "languages" in saved or not (saved or toml.exists()):
        return None
    try:
        import tomllib

        raw = tomllib.loads(toml.read_text(encoding="utf-8")) if toml.exists() else {}
    except (OSError, ValueError):
        return None
    if "languages" in raw:
        return None
    ui_lang = saved.get("ui_lang", raw.get("ui_lang", "zh"))
    if ui_lang not in LEGACY:  # not implied by what it had: the default applies
        return None
    saved["languages"] = list(LEGACY)
    (data_dir / "settings.json").write_text(json.dumps(saved, ensure_ascii=False, indent=1), encoding="utf-8")
    return list(LEGACY)
