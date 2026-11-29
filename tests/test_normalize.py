"""Unit tests for the rule-based TTS text normalizer."""

from tts_summarizer.normalize import normalize_text


def test_decimal_numbers():
    assert normalize_text("pi is 3.14 roughly") == "pi is 3 point 14 roughly"
    assert normalize_text("value 0.05") == "value 0 point 0 5"
    assert normalize_text("pi is 3.14159") == "pi is 3 point 1 4 1 5 9"


def test_version_numbers():
    assert normalize_text("upgrade to 1.2.3 now") == "upgrade to 1 point 2 point 3 now"


def test_time_of_day_with_meridiem():
    assert normalize_text("meet at 3:45 pm") == "meet at 3 45 pm"
    assert normalize_text("meet at 9:05 a.m.") == "meet at 9 oh 5 am"
    assert normalize_text("deadline 11:00 PM") == "deadline 11 pm"


def test_time_of_day_bare_and_at():
    assert normalize_text("at 9:00 we start") == "at 9 we start"
    assert normalize_text("at 14:30 sharp") == "at 14 30 sharp"
    assert normalize_text("around 9:30 tomorrow") == "around 9 30 tomorrow"


def test_durations_hms():
    assert normalize_text("video length 1:30:00") == "video length 1 hour 30 minutes"
    assert normalize_text("runtime 0:45:00") == "runtime 45 minutes"
    assert normalize_text("took 0:00:10") == "took 10 seconds"


def test_durations_context_and_compact():
    assert normalize_text("it lasts 1:30") == "it lasts 1 hour 30 minutes"
    assert normalize_text("for 2:15 total") == "for 2 hours 15 minutes total"
    assert normalize_text("the clip is 1:30 long") == "the clip is 1 hour 30 minutes long"
    assert normalize_text("wait 2h30m") == "wait 2 hours 30 minutes"
    assert normalize_text("takes 45 min") == "takes 45 minutes"
    assert normalize_text("retry after 30s") == "retry after 30 seconds"
    assert normalize_text("hold 2h") == "hold 2 hours"
    assert normalize_text("ship in 3d") == "ship in 3 days"


def test_3d_graphics_not_days():
    assert normalize_text("a 3d printing project") == "a 3d printing project"
    assert normalize_text("3D model") == "3D model"


def test_dates_iso_and_slash():
    assert normalize_text("shipped on 2026-11-28") == "shipped on November 28 2026"
    assert normalize_text("due 11/28/2026") == "due November 28 2026"
    assert normalize_text("due 3/5/26") == "due March 5 2026"


def test_invalid_dates_untouched():
    assert normalize_text("ratio 13/45/2026 stays") == "ratio 13/45/2026 stays"


def test_slash_tokens():
    assert normalize_text("open 24/7") == "open 24 7"
    assert normalize_text("use and/or") == "use and or"
    assert normalize_text("send w/ tracking") == "send with tracking"
    assert normalize_text("leave w/o a note") == "leave without a note"
    assert normalize_text("the input/output pair") == "the input slash output pair"


def test_fractions():
    assert normalize_text("add 1/2 cup") == "add one half cup"
    assert normalize_text("about 3/4 done") == "about three quarters done"


def test_abbreviations():
    assert normalize_text("fast, e.g. today") == "fast, for example today"
    assert normalize_text("i.e. the local one") == "that is the local one"
    assert normalize_text("cats, dogs, etc.") == "cats, dogs, etcetera."
    assert normalize_text("cats, dogs, etc. Then stop.") == "cats, dogs, etcetera. Then stop."
    assert normalize_text("apples vs. pears") == "apples versus pears"
    assert normalize_text("Dr. Smith met Mr. Lee") == "Doctor Smith met Mister Lee"
    assert normalize_text("see No. 5") == "see number 5"
    assert normalize_text("approx. 20 items") == "approximately 20 items"


def test_symbols():
    assert normalize_text("it cost $40") == "it cost 40 dollars"
    assert normalize_text("pay $3.50") == "pay 3 point 50 dollars"
    assert normalize_text("about 50% done") == "about 50 percent done"
    assert normalize_text("cats & dogs") == "cats and dogs"
    assert normalize_text("it is 20°C outside") == "it is 20 degrees Celsius outside"
    assert normalize_text("at 98°F") == "at 98 degrees Fahrenheit"


def test_plain_text_unchanged():
    src = "The deploy finished and all checks passed on the staging host."
    assert normalize_text(src) == src


def test_idempotent_on_own_output():
    src = "At 3:45 pm on 2026-11-28 the 1:30:00 run hit 3.14 GB, 24/7, w/ $40 and 50%."
    once = normalize_text(src)
    assert normalize_text(once) == once