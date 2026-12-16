import time

from airvibe.keys import HoldKey, TapKey


def make():
    events = []
    k = HoldKey(lambda: events.append("start"), lambda discard: events.append("discard" if discard else "send"),
                key="shift_r", hold_s=0.05)
    return k, events


def test_holding_alone_talks_and_release_sends():
    k, ev = make()
    k.press("shift_r")
    for _ in range(3):
        k.press("shift_r")  # key repeat while held
    time.sleep(0.1)
    k.release("shift_r")
    assert ev == ["start", "send"]


def test_a_quick_tap_does_nothing():
    k, ev = make()
    k.press("shift_r")
    k.release("shift_r")
    time.sleep(0.1)
    assert ev == []


def test_typing_a_capital_never_starts():
    k, ev = make()
    k.press("shift_r")
    k.press("a")  # Shift+A within the hold time
    time.sleep(0.1)
    k.release("shift_r")
    assert ev == []


def test_typing_after_it_started_throws_the_recording_away():
    k, ev = make()
    k.press("shift_r")
    time.sleep(0.1)
    k.press("t")
    k.release("shift_r")
    assert ev == ["start", "discard"]


def test_other_shift_is_not_the_talk_key():
    k, ev = make()
    k.press("shift")  # left Shift
    time.sleep(0.1)
    k.release("shift")
    assert ev == []


def test_mouse_button_on_f14_starts_at_once_and_ignores_other_keys():
    ev = []
    k = HoldKey(lambda: ev.append("start"), lambda discard: ev.append("discard" if discard else "send"), key="f14")
    assert k.hold_s == 0 and not k.modifier
    k.press("f14")
    time.sleep(0.05)
    k.press("w")  # another key held while talking
    k.press("f14")  # repeat
    k.release("f14")
    assert ev == ["start", "send"]


def test_tap_key_fires_once_per_press():
    taps = []
    k = TapKey(lambda: taps.append(1), key="f12")
    k.press("f12"); k.press("f12"); k.press("f12")  # held: auto-repeat does not take more shots
    k.release("f12")
    k.press("a"); k.release("a")
    k.press("f12"); k.release("f12")
    assert taps == [1, 1]
