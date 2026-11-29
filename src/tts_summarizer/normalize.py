"""Text normalization for TTS: rewrite TTS-hostile tokens into spoken words.

Two stages, pluggable per config (``normalization.mode``):

- **rules** (default): deterministic, dependency-free pattern rewriting.
  Covers the pattern classes TTS engines read badly: decimal numbers and
  versions, times/timestamps (time-of-day vs durations), dates,
  slash-separated tokens (24/7, and/or, w/o), common abbreviations and
  symbols ($, %, &, degrees). Always safe to run, never fails.
- **rules+llm** / **llm**: an optional model pass over the text using the
  same backend abstraction as summarization (local llama.cpp or remote
  hub-credential backend). If the backend is unavailable or returns
  unusable output, the service degrades gracefully: rules+llm returns the
  rule-normalized text, llm passes the original text through unchanged —
  synthesis is never failed because of the normalizer.

The rule layer is idempotent for its own outputs and never removes
information; it only rewrites how tokens will be *heard*.
"""

from __future__ import annotations

import re

NORMALIZE_SYSTEM_PROMPT = (
    "You rewrite text so a text-to-speech engine can read it aloud "
    "naturally. Expand abbreviations, symbols, numbers, dates, times and "
    "other tokens a TTS engine would read badly into plain spoken words. "
    "Keep the language, wording, meaning and sentence structure exactly "
    "as given; change only what a listener would otherwise hear wrong. "
    "Respond with the rewritten text only — no explanations, no quotes, "
    "no markdown."
)

_MONTHS = {
    1: "January", 2: "February", 3: "March", 4: "April", 5: "May",
    6: "June", 7: "July", 8: "August", 9: "September", 10: "October",
    11: "November", 12: "December",
}

_FRACTIONS = {
    "1/2": "one half", "1/3": "one third", "2/3": "two thirds",
    "1/4": "one quarter", "3/4": "three quarters", "1/8": "one eighth",
    "3/8": "three eighths", "5/8": "five eighths",
}

_CURRENCY = {"$": "dollars", "€": "euros", "£": "pounds"}


def _spoken_minutes(minutes: str) -> str:
    """Spoken form of the minutes field of a clock time.

    "00" is dropped (callers handle it), "05" becomes "oh 5", otherwise
    the two-digit group is spoken as-is ("45").
    """
    if minutes == "00":
        return ""
    if minutes.startswith("0") and len(minutes) == 2:
        return f"oh {int(minutes)}"
    return minutes


def _spoken_fraction_part(part: str) -> str:
    """Spoken form of a decimal/version component after the first.

    Short groups speak as a whole ("14"); leading-zero or long groups
    speak digit-by-digit ("05" -> "0 5", "14159" -> "1 4 1 5 9").
    """
    if len(part) <= 2 and not part.startswith("0"):
        return part
    return " ".join(part)


# -- individual pattern classes -------------------------------------------

def _normalize_currency(text: str) -> str:
    for symbol, word in _CURRENCY.items():
        text = re.sub(
            re.escape(symbol) + r"\s?(\d[\d,]*(?:\.\d+)?)\b",
            rf"\1 {word}",
            text,
        )
    return text


def _normalize_percent(text: str) -> str:
    return re.sub(r"\b(\d[\d,]*(?:\.\d+)?)\s?%", r"\1 percent", text)


def _normalize_temperature(text: str) -> str:
    text = re.sub(r"(\d[\d,]*)\s?°\s?[Cc]\b", r"\1 degrees Celsius", text)
    text = re.sub(r"(\d[\d,]*)\s?°\s?[Ff]\b", r"\1 degrees Fahrenheit", text)
    return text


def _normalize_iso_dates(text: str) -> str:
    def repl(m: re.Match) -> str:
        year, month, day = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if not (1 <= month <= 12 and 1 <= day <= 31):
            return m.group(0)
        return f"{_MONTHS[month]} {day} {year}"

    return re.sub(r"\b(\d{4})-(\d{2})-(\d{2})\b", repl, text)


def _normalize_slash_dates(text: str) -> str:
    def repl(m: re.Match) -> str:
        month, day = int(m.group(1)), int(m.group(2))
        year = m.group(3)
        if not (1 <= month <= 12 and 1 <= day <= 31):
            return m.group(0)
        if len(year) == 2:
            year = ("20" if int(year) < 70 else "19") + year
        return f"{_MONTHS[month]} {day} {year}"

    return re.sub(r"\b(\d{1,2})/(\d{1,2})/(\d{4}|\d{2})\b", repl, text)


def _normalize_clock_times(text: str) -> str:
    """Time-of-day: '3:45 pm', '9:05 a.m.', 'at 14:30', bare '9:30'."""

    def with_meridiem(m: re.Match) -> str:
        hour, minutes, ampm = m.group(1), m.group(2), m.group(3).lower() + "m"
        spoken_min = _spoken_minutes(minutes)
        parts = [hour] + ([spoken_min] if spoken_min else []) + [ampm]
        return " ".join(parts)

    # 3:45pm / 3:45 pm / 3:45 p.m. / 3:45 PM
    text = re.sub(
        r"\b(\d{1,2}):(\d{2})\s*([ap])\.?\s?m\.?(?=\b|\s|$)",
        with_meridiem,
        text,
        flags=re.I,
    )

    def at_time(m: re.Match) -> str:
        hour, minutes = m.group(1), m.group(2)
        spoken_min = _spoken_minutes(minutes)
        return f"at {hour} {spoken_min}".strip() if spoken_min else f"at {hour}"

    # "at 9:05" / "at 14:30" — explicitly a clock time
    text = re.sub(r"\bat\s+(\d{1,2}):(\d{2})\b", at_time, text)

    def bare_time(m: re.Match) -> str:
        hour, minutes = m.group(1), m.group(2)
        spoken_min = _spoken_minutes(minutes)
        return f"{hour} {spoken_min}".strip() if spoken_min else hour

    # Bare H:MM defaults to time-of-day ("9:30" -> "9 30").
    text = re.sub(r"\b(\d{1,2}):(\d{2})\b", bare_time, text)
    return text


def _normalize_durations(text: str) -> str:
    """Durations: '1:30:00', 'for 1:30', '2h30m', '45 min', '30s', '3d'."""

    def hms(m: re.Match) -> str:
        h, mnt, s = int(m.group(1)), int(m.group(2)), int(m.group(3))
        parts = []
        if h:
            parts.append(f"{h} hour{'s' if h != 1 else ''}")
        if mnt:
            parts.append(f"{mnt} minute{'s' if mnt != 1 else ''}")
        if s:
            parts.append(f"{s} second{'s' if s != 1 else ''}")
        return " ".join(parts) if parts else "0 seconds"

    # H:MM:SS is treated as a duration (media/runtime context).
    text = re.sub(r"\b(\d{1,3}):([0-5]?\d):([0-5]?\d)\b", hms, text)

    def dur(m: re.Match) -> str:
        h, mnt = int(m.group(2)), int(m.group(3))
        parts = []
        if h:
            parts.append(f"{h} hour{'s' if h != 1 else ''}")
        if mnt or not parts:
            parts.append(f"{mnt} minute{'s' if mnt != 1 else ''}")
        return " ".join(parts)

    # "for 1:30", "lasted 2:15", "runtime 0:45" — duration context.
    text = re.sub(
        r"\b(for|lasts|lasted|runtime|duration|length|took|takes|runs)\s+"
        r"(?:about\s+|around\s+|roughly\s+)?(\d{1,3}):(\d{2})\b",
        lambda m: f"{m.group(1)} {dur(m)}",
        text,
    )
    # "1:30 long" / "1:30 total"
    def dur_suffix(m: re.Match) -> str:
        h, mnt = int(m.group(1)), int(m.group(2))
        parts = []
        if h:
            parts.append(f"{h} hour{'s' if h != 1 else ''}")
        if mnt or not parts:
            parts.append(f"{mnt} minute{'s' if mnt != 1 else ''}")
        return " ".join(parts) + f" {m.group(3)}"

    text = re.sub(r"\b(\d{1,3}):(\d{2})\s+(long|total)\b", dur_suffix, text)

    # Compact forms. Combined first: "2h30m" -> "2 hours 30 minutes".
    text = re.sub(
        r"\b(\d+)\s?h\s?(\d+)\s?m\b",
        lambda m: f"{m.group(1)} hours {m.group(2)} minutes",
        text,
    )
    text = re.sub(r"\b(\d+)\s?(?:hrs?|hours)\b", r"\1 hours", text)
    text = re.sub(r"\b(\d+)\s?mins?\b", r"\1 minutes", text)
    text = re.sub(r"\b(\d+)\s?secs?\b", r"\1 seconds", text)
    # Attached single letters, lowercase only ("2h", "30m", "30s", "3d");
    # uppercase ("3D") is left alone. "Ns of" (e.g. "1000s of") is skipped.
    text = re.sub(r"\b(\d+)h\b", r"\1 hours", text)
    text = re.sub(r"\b(\d+)m\b", r"\1 minutes", text)
    text = re.sub(r"\b(\d+)s\b(?! of\b)", r"\1 seconds", text)
    # "3d" -> "3 days" except 3D-graphics contexts ("3d printing").
    text = re.sub(
        r"\b(\d+)d\b(?!\s*(?:print|model|render|graphic|display|game|tv))",
        r"\1 days",
        text,
    )
    return text


def _normalize_decimals(text: str) -> str:
    """Decimals and dotted version numbers: '3.14', '0.05', '1.2.3'."""

    def repl(m: re.Match) -> str:
        parts = m.group(0).split(".")
        out = parts[0]
        for part in parts[1:]:
            out += " point " + _spoken_fraction_part(part)
        return out

    return re.sub(r"\b\d+(?:\.\d+)+\b", repl, text)


def _normalize_slashes(text: str) -> str:
    """Slash-separated tokens: 24/7, and/or, w/, w/o, input/output, 1/2."""
    text = re.sub(r"\band\s?/\s?or\b", "and or", text, flags=re.I)
    text = re.sub(r"\bw/o\b", "without", text)
    text = re.sub(r"\bw/\s+", "with ", text)
    text = re.sub(r"\bw/(?=\S)", "with ", text)

    def numeric(m: re.Match) -> str:
        token = f"{m.group(1)}/{m.group(2)}"
        if token in _FRACTIONS:
            return _FRACTIONS[token]
        return f"{m.group(1)} {m.group(2)}"

    # Dates were already expanded, so remaining digit/digit is a ratio,
    # fraction or "24/7"-style token. Skip anything that still looks like
    # part of a three-part date ("13/45/2026") — leave those untouched.
    text = re.sub(
        r"(?<!/)\b(\d+)\s?/\s?(\d+)\b(?!\s?/\s?\d)",
        numeric,
        text,
    )
    # Remaining word/word pairs are spoken with "slash" ("input/output").
    text = re.sub(r"\b([A-Za-z]+)\s?/\s?([A-Za-z]+)\b", r"\1 slash \2", text)
    return text


def _normalize_abbreviations(text: str) -> str:
    # Latin abbreviations. "e.g."/"i.e." periods are never sentence ends.
    text = re.sub(r"\be\.\s?g\.", "for example", text, flags=re.I)
    text = re.sub(r"\bi\.\s?e\.", "that is", text, flags=re.I)
    # "etc." doubles as a sentence terminator when followed by
    # whitespace/end — keep the period in that case.
    text = re.sub(r"\betc\.(?=\s|$)", "etcetera.", text, flags=re.I)
    text = re.sub(r"\betc\.(?=\S)", "etcetera", text, flags=re.I)
    text = re.sub(r"\bvs\.?(?=\s|$)", "versus", text, flags=re.I)
    text = re.sub(r"\bapprox\.", "approximately", text, flags=re.I)
    text = re.sub(r"\bFig\.", "figure", text)
    text = re.sub(r"\bNo\.\s*(\d)", r"number \1", text)
    text = re.sub(r"\bDr\.", "Doctor", text)
    text = re.sub(r"\bMr\.", "Mister", text)
    text = re.sub(r"\bMrs\.", "Missus", text)
    text = re.sub(r"\bMs\.", "Miss", text)
    text = re.sub(r"\bProf\.", "Professor", text)
    return text


def _normalize_symbols(text: str) -> str:
    text = re.sub(r"\s*&\s*", " and ", text)
    return text


_RULES = (
    _normalize_currency,
    _normalize_percent,
    _normalize_temperature,
    _normalize_iso_dates,
    _normalize_slash_dates,
    _normalize_durations,
    _normalize_clock_times,
    _normalize_decimals,
    _normalize_slashes,
    _normalize_abbreviations,
    _normalize_symbols,
)


def normalize_text(text: str) -> str:
    """Apply the full deterministic rule stack to ``text``."""
    out = text or ""
    for rule in _RULES:
        out = rule(out)
    return out


__all__ = ["normalize_text", "NORMALIZE_SYSTEM_PROMPT"]