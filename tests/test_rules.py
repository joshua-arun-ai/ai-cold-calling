from datetime import datetime, time

import pytest

from callcentre.leads import read_leads, read_numbers
from callcentre.rules import OUTCOMES, RETRY_AFTER, Window, pick_variant, settle, tripped
from engine.calls import UK, is_opt_out


def test_every_outcome_can_be_settled():
    for outcome in OUTCOMES:
        after = settle(outcome, False, attempts=1, line_retries=1)
        assert (after.state == "waiting") == (after.wait is not None)


def test_opt_out_beats_everything():
    for outcome in OUTCOMES:
        assert settle(outcome, True, 1, 1).state == "do_not_call"


def test_someone_who_answered_is_never_called_again():
    assert settle("answered", False, 1, 0).state == "done"


def test_tries_run_out():
    assert settle("no_answer", False, 2, 0).wait == RETRY_AFTER["no_answer"]
    assert settle("no_answer", False, 3, 0).state == "exhausted"
    assert settle("bad_number", False, 1, 0).state == "exhausted"


def test_line_problems_back_off_and_do_not_use_up_tries():
    waits = [settle("line_problem", False, 0, n).wait for n in range(1, 6)]
    assert waits == [300, 900, 2700, 8100, 14400]
    assert settle("line_problem", False, 0, 6).state == "exhausted"


def test_window_opens_on_the_right_days_in_uk_time():
    week = Window((0, 1, 2, 3, 4), time(9), time(18))
    friday_evening = datetime(2026, 12, 18, 18, 0, tzinfo=UK)
    assert week.is_open(friday_evening.replace(hour=17, minute=59))
    assert not week.is_open(friday_evening)
    assert week.next_open(friday_evening) == datetime(2026, 12, 21, 9, 0, tzinfo=UK)
    # The clocks go forward on Sunday 28 March 2027. Monday still opens at 9am UK time.
    opens = week.next_open(datetime(2027, 3, 26, 20, 0, tzinfo=UK))
    assert (opens.astimezone(UK).day, opens.astimezone(UK).hour) == (29, 9)


@pytest.mark.parametrize("days, start, end", [((), 9, 18), ((7,), 9, 18), ((0,), 18, 9), ((0,), 7, 18), ((0,), 9, 22)])
def test_unlawful_or_empty_windows_are_refused(days, start, end):
    with pytest.raises(ValueError):
        Window(days, time(start), time(end))


def test_breakers():
    assert tripped(["line_problem"] * 5)
    assert not tripped(["line_problem"] * 4 + ["no_answer"])
    assert tripped(["ai_failed"] * 3 + ["answered"])
    assert not tripped([])


def test_versions_are_shared_out_and_stick():
    numbers = [f"+4477009{n:05}" for n in range(4000)]
    picks = [pick_variant("1", n, [75, 25]) for n in numbers]
    assert 0.70 < picks.count(0) / len(picks) < 0.80
    assert picks == [pick_variant("1", n, [75, 25]) for n in numbers]


@pytest.mark.parametrize("said", [
    "Please don't call me again", "Don\u2019t ring this number", "stop calling", "take me off your list",
    "remove my number", "never call here again", "I want to opt out", "unsubscribe me", "do not contact us",
])
def test_opt_outs_are_heard(said):
    assert is_opt_out([{"role": "user", "text": said}])


@pytest.mark.parametrize("said", [
    "Take me through it", "I never had a call about that", "Call me tomorrow", "I don't know", "Remove the old boiler",
])
def test_other_things_are_not_opt_outs(said):
    assert not is_opt_out([{"role": "user", "text": said}])


def test_the_ai_saying_it_does_not_count():
    assert not is_opt_out([{"role": "assistant", "text": "We won't call again. Do not call list updated."}])


def test_leads_are_read_and_problems_reported():
    leads, problems = read_leads(
        "\ufeffMobile;First Name;Consent\n07700 900123;Amira;Web form 1 Dec\n7700900124;Ben;no\n"
        "+447700900123;Copy;x\n12345;Bad;x\n;None;x\n\n")
    assert [(x.number, x.details, x.consent) for x in leads] == [
        ("+447700900123", {"first_name": "Amira"}, "Web form 1 Dec"),
        ("+447700900124", {"first_name": "Ben"}, ""),
    ]
    assert [p["row"] for p in problems] == [4, 5, 6]
    assert "Same number as row 2" in problems[0]["problem"]


@pytest.mark.parametrize("text", ["", "name,email\nA,b", "phone,phone\n1,2"])
def test_unusable_lead_lists_are_refused(text):
    with pytest.raises(ValueError):
        read_leads(text)


def test_numbers_are_pulled_from_pasted_text():
    assert read_numbers("07700 900123\n+447700900123, nonsense\n07700900124") == (["+447700900123", "+447700900124"], 1)
