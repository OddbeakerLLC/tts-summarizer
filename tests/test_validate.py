"""Tests for the provider-agnostic validation layer."""

from tts_summarizer.validate import is_garbage, split_sentences, validate_summary

GOOD = (
    "The deploy finished and all checks passed. "
    "The new build is live on the staging host."
)


def test_accepts_two_clean_sentences():
    assert validate_summary(GOOD).ok


def test_rejects_one_sentence():
    res = validate_summary("Only one sentence here.")
    assert not res.ok and "sentence" in res.reason


def test_rejects_three_sentences():
    res = validate_summary("One. Two. Three.")
    assert not res.ok


def test_rejects_code_fences():
    res = validate_summary("```Two sentences here. And another one.```")
    assert not res.ok


def test_rejects_tldr_prefix():
    res = validate_summary("TLDR: Two sentences here. And another one follows.")
    assert not res.ok


def test_rejects_markdown_bullet():
    res = validate_summary("- Two sentences here. And another one follows.")
    assert not res.ok


def test_rejects_multiline():
    res = validate_summary("First sentence ends here.\nSecond sentence ends here.")
    assert not res.ok


def test_rejects_too_long():
    long_text = GOOD + " " + ("word " * 200)
    res = validate_summary(long_text)
    assert not res.ok and "long" in res.reason


def test_rejects_too_short():
    res = validate_summary("Short.")
    assert not res.ok


def test_abbreviations_do_not_split():
    text = "The U.S. team shipped the fix today. It is already live for everyone."
    assert validate_summary(text).ok


def test_split_sentences_basic():
    assert len(split_sentences(GOOD)) == 2


def test_garbage_echo_of_instruction():
    assert is_garbage("Here are exactly two sentences about your request.")


def test_garbage_repetition():
    assert is_garbage("the the the the the the the")


def test_real_prose_is_not_garbage():
    assert not is_garbage(GOOD)