"""The enrolment window's pairing code (DR-42), in memory alone: a wrong code from anyone counts,
and the PAIRING_WRONG_MAXth closes the window with the reason the page shows. Part I's review
measured about 1,200 guesses a window before this count (probe: four addresses at the rate limit).
Made-up values only; no store."""

from __future__ import annotations

from gateway import outside


def _window():
    now = [100.0]
    return outside.Window(clock=lambda: now[0]), now


def test_the_code_is_eight_digits_and_typed_with_spaces_or_dashes():
    window, _ = _window()
    code = window.open()
    assert len(code) == outside.PAIRING_DIGITS == 8 and code.isdigit()
    assert outside.pairing_as_typed(f"{code[:4]} {code[4:]}") == code
    assert outside.pairing_as_typed(f"{code[:4]}-{code[4:]}") == code
    assert outside.pairing_as_typed(code[:6]) is None          # a six-digit code no longer fits


def test_wrong_codes_close_the_window_after_the_most_it_takes():
    window, _ = _window()
    code = window.open()
    wrong = str((int(code) + 1) % 10 ** outside.PAIRING_DIGITS).zfill(outside.PAIRING_DIGITS)
    answers = [window.take(x) for x in [wrong, None, "", "abc", wrong]]
    assert answers == ["wrong"] * (outside.PAIRING_WRONG_MAX - 1) + ["closed"]
    assert window.take(code) == "shut" and window.left() == 0 and window.pairing() is None
    assert window.ended() == outside.WRONG_CODES


def test_a_bounded_number_of_guesses_per_opening_however_many_addresses():
    """The probe's poller (four addresses, 60 a minute each, 300 s): every guess past the fifth finds
    the window shut, so one opening gives a chance of 5 in 10**8."""
    window, now = _window()
    window.open()
    tried = taken = 0
    while now[0] < 400:
        for _ in range(4):
            found = window.take(str(tried).zfill(outside.PAIRING_DIGITS))
            tried += found != "shut"
            taken += found == "taken"
        now[0] += 1.0
    assert tried == outside.PAIRING_WRONG_MAX and not taken


def test_the_user_reopening_starts_afresh_and_closing_clears_the_reason():
    window, _ = _window()
    code = window.open()
    for _ in range(outside.PAIRING_WRONG_MAX):
        window.take("00000000" if code != "00000000" else "11111111")
    assert window.ended() == outside.WRONG_CODES
    fresh = window.open()
    assert window.ended() is None and window.left() == outside.WINDOW_S
    for _ in range(outside.PAIRING_WRONG_MAX - 1):
        assert window.take("x") == "wrong"
    assert window.take(f"{fresh[:4]} {fresh[4:]}") == "taken" and window.ended() is None
    window.open()
    window.close()
    assert window.ended() is None and window.take(fresh) == "shut"
