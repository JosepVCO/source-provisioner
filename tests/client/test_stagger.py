import pytest

from provisioner.stagger import StaggerError, compute_slots, format_hhmm, parse_hhmm


def ids(n):
    return [f"acct{1000 + i:04d}" for i in range(n)]


def test_one_account_starts_at_the_start_time():
    assert compute_slots(["acct1"], "02:00") == {"acct1": "02:00"}


def test_no_accounts_is_an_empty_window():
    assert compute_slots([], "02:00") == {}


def test_seventy_accounts_use_seventy_slots_not_a_hundred():
    slots = compute_slots(ids(70), "02:00")
    assert len(slots) == 70
    assert slots["acct1000"] == "02:00" and slots["acct1001"] == "02:01"
    assert slots["acct1069"] == "03:09"  # 02:00 + 69 minutes


def test_exactly_the_ceiling_fits():
    slots = compute_slots(ids(100), "02:00")
    assert len(slots) == 100 and slots["acct1099"] == "03:39"


def test_one_over_the_ceiling_is_an_error_that_says_what_to_do():
    with pytest.raises(StaggerError) as exc:
        compute_slots(ids(101), "02:00", window="dataset 'orders'")
    msg = str(exc.value)
    assert "dataset 'orders' has 101 accounts" in msg and "at most 100" in msg
    assert "separate run" in msg and "own start time" in msg


def test_custom_ceiling():
    assert len(compute_slots(ids(5), "02:00", max_per_window=5)) == 5
    with pytest.raises(StaggerError, match="at most 5"):
        compute_slots(ids(6), "02:00", max_per_window=5)


def test_custom_interval():
    slots = compute_slots(ids(4), "02:00", interval_minutes=5)
    assert list(slots.values()) == ["02:00", "02:05", "02:10", "02:15"]


def test_default_interval_is_one_minute():
    assert list(compute_slots(ids(3), "10:58").values()) == ["10:58", "10:59", "11:00"]


def test_window_ending_exactly_at_the_last_minute_of_the_day_is_allowed():
    assert compute_slots(ids(30), "23:30")["acct1029"] == "23:59"


def test_running_past_midnight_is_an_error():
    with pytest.raises(StaggerError, match="past midnight"):
        compute_slots(ids(31), "23:30")


def test_order_depends_on_account_id_not_on_input_order():
    shuffled = ["acct3", "acct1", "acct2"]
    assert compute_slots(shuffled, "02:00") == compute_slots(sorted(shuffled), "02:00")
    assert compute_slots(shuffled, "02:00") == {
        "acct1": "02:00",
        "acct2": "02:01",
        "acct3": "02:02",
    }


def test_is_deterministic():
    assert compute_slots(ids(50), "05:15", 3) == compute_slots(ids(50), "05:15", 3)


def test_duplicate_ids_rejected():
    with pytest.raises(StaggerError, match="duplicate"):
        compute_slots(["a1", "a1"], "02:00")


@pytest.mark.parametrize("start", ["2:00", "24:00", "02:60", "0200", "", "ab:cd", "02:00:00"])
def test_bad_start_times(start):
    with pytest.raises(StaggerError, match="HH:MM"):
        compute_slots(["a1"], start)


@pytest.mark.parametrize("kwargs", [{"interval_minutes": 0}, {"max_per_window": 0}])
def test_bad_parameters(kwargs):
    with pytest.raises(StaggerError):
        compute_slots(["a1"], "02:00", **kwargs)


def test_hhmm_round_trip():
    for text in ("00:00", "09:05", "23:59"):
        assert format_hhmm(parse_hhmm(text)) == text
