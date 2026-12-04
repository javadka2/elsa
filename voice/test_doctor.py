"""Run from the ELSA-full folder:  python3 -m voice.test_doctor"""
from voice.doctor import (
    FAIL, OK, WARN, classify_wake, input_device_advice, judge_level, judge_service_vs_test, judge_wake_loop,
)


def test_wake_judgement():
    assert classify_wake(0.81, 0.5)[0] == OK
    status, detail = classify_wake(0.31, 0.5)
    assert status == WARN and "0.25" in detail            # suggests a lower threshold
    assert classify_wake(0.02, 0.5)[0] == FAIL


def test_a_model_that_fires_in_a_quiet_room_is_a_failure_even_if_it_also_hears_you():
    status, detail = classify_wake(0.65, 0.4, ambient=0.65)       # "heard" without anyone speaking
    assert status == FAIL and "BY ITSELF" in detail and "0.75" in detail
    assert classify_wake(0.65, 0.4, ambient=0.05)[0] == OK
    status, detail = classify_wake(0.31, 0.5, ambient=0.2)
    assert status == WARN and "0.25" in detail                    # never suggest a threshold below the room noise


def test_level_and_device_judgement():
    assert judge_level(5)[0] == FAIL and judge_level(120)[0] == WARN and judge_level(4000)[0] == OK
    assert input_device_advice("Haylou GT7", None)[0] == WARN         # a headset as default input
    assert input_device_advice("MacBook Pro Microphone", None)[0] == OK
    assert input_device_advice("Haylou GT7", "MacBook")[0] == OK



def test_a_stuck_or_dead_service_is_called_out():
    assert judge_wake_loop(None)[0] == FAIL
    assert judge_wake_loop({"alive": False, "last_error": "boom"})[0] == FAIL
    status, detail = judge_wake_loop({"alive": True, "seconds_since_frame": 42.0, "frames": 5})
    assert status == FAIL and "stuck" in detail
    assert judge_wake_loop({"alive": True, "seconds_since_frame": 0.1, "frames": 900})[0] == OK
    status, detail = judge_wake_loop({"alive": True, "seconds_since_frame": 0.1, "digital_silence_for": 30.0})
    assert status == FAIL and "Start ELSA Voice.command" in detail and "digital silence" in detail


def test_service_that_missed_what_the_test_heard_is_a_failure():
    before = {"wake_count": 0}
    deaf = {"wake_count": 0, "wake_loop": {"recent_peak": 0.01}}
    status, detail = judge_service_vs_test(0.63, 0.4, before, deaf)
    assert status == FAIL and "RUNNING service" in detail
    assert judge_service_vs_test(0.63, 0.4, before, {"wake_count": 1, "wake_loop": {"recent_peak": 0.7}})[0] == OK
    assert judge_service_vs_test(0.63, 0.4, before, {"wake_count": 0, "wake_loop": {"recent_peak": 0.7}})[0] == WARN


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("voice doctor tests passed")
