"""Provider-agnostic validation of summarizer output.

The hub's contract: a spoken-style summary of exactly two complete,
plain-prose sentences. This layer is identical for every backend (local
llama.cpp or remote OpenAI-compatible API); backends only *produce*
candidate text, validation decides whether it is usable.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# Markdown / fence / prefix artifacts that must never reach the TTS pipe.
_FORBIDDEN_PATTERNS = (
    re.compile(r"```"),               # code fences
    re.compile(r"^\s*(tldr|summary|in summary|tl;dr)\b[:\- ]*", re.I),
    re.compile(r"^#+\s"),             # markdown heading
    re.compile(r"^[\*\-\+]\s"),       # markdown bullet
    re.compile(r"^\s*\d+[\.\)]\s"),   # numbered list
)

# Sentence terminator followed by whitespace or end of string. Keeps
# common abbreviations (e.g. "e.g.", "U.S.") from splitting sentences.
_SENTENCE_END = re.compile(r"[.!?](?=\s|$)")
_ABBREV = re.compile(r"(?:\b(?:e\.g|i\.e|etc|vs|dr|mr|mrs|ms|st|no)\.|\b[A-Za-z]\.)$", re.I)


@dataclass
class ValidationResult:
    ok: bool
    reason: str = ""


def split_sentences(text: str) -> list[str]:
    """Split plain prose into sentences (best effort, no NLP deps)."""
    parts: list[str] = []
    start = 0
    for m in _SENTENCE_END.finditer(text):
        end = m.end()
        candidate = text[start:end]
        if _ABBREV.search(candidate):
            continue  # abbreviation period, not a sentence end
        parts.append(candidate.strip())
        start = end
    tail = text[start:].strip()
    if tail:
        parts.append(tail)
    return [p for p in parts if p]


def validate_summary(text: str, *, min_sentences: int = 2, max_sentences: int = 2,
                     min_chars: int = 20, max_chars: int = 480) -> ValidationResult:
    if text is None:
        return ValidationResult(False, "empty output")
    cleaned = text.strip()
    if not cleaned:
        return ValidationResult(False, "empty output")
    if "\n" in cleaned:
        return ValidationResult(False, "multi-line output is not speech-friendly")
    if len(cleaned) < min_chars:
        return ValidationResult(False, f"too short ({len(cleaned)} < {min_chars} chars)")
    if len(cleaned) > max_chars:
        return ValidationResult(False, f"too long ({len(cleaned)} > {max_chars} chars)")
    for pattern in _FORBIDDEN_PATTERNS:
        if pattern.search(cleaned):
            return ValidationResult(False, f"forbidden pattern {pattern.pattern!r}")
    sentences = split_sentences(cleaned)
    if len(sentences) < min_sentences:
        return ValidationResult(False, f"only {len(sentences)} sentence(s), need {min_sentences}")
    if len(sentences) > max_sentences:
        return ValidationResult(False, f"{len(sentences)} sentences, limit is {max_sentences}")
    if any(len(s) < 8 for s in sentences):
        return ValidationResult(False, "degenerate (near-empty) sentence")
    if not all(_SENTENCE_END.search(s) for s in sentences[:-1]):
        return ValidationResult(False, "first sentence is not terminated")
    if not _SENTENCE_END.search(sentences[-1]):
        return ValidationResult(False, "final sentence is not terminated")
    return ValidationResult(True)


def is_garbage(text: str) -> bool:
    """Cheap garbage detector: echo of the instruction, or degenerate repetition."""
    if not text or not text.strip():
        return True
    lowered = text.strip().lower()
    if "two sentences" in lowered or "exactly two" in lowered:
        return True
    words = lowered.split()
    if len(words) >= 6 and len(set(words)) <= len(words) // 2:
        return True  # mostly repeated words
    return False