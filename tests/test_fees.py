from datetime import datetime, timezone

import pytest

from ledger.fees import FeeSchedule, FeeState, coefs, fee_per_fill
from tests.fakes import FakeClient


def utc(*a):
    return datetime(*a, tzinfo=timezone.utc)


def test_taker_fee_at_50c_is_1_75c():
    taker, _ = coefs(FeeState("quadratic", 1.0))
    assert fee_per_fill(taker, 0.50, 1) == 0.0175


@pytest.mark.parametrize("fee_type,expected", [
    ("quadratic", (0.07, 0.0)),
    ("quadratic_with_maker_fees", (0.07, 0.0175)),
    ("quadratic_with_combo_maker_fees", (0.07, 0.035)),
    ("flat", (0.035, 0.0)),
    ("something_new", (0.07, 0.0)),
])
def test_coefs(fee_type, expected):
    assert coefs(FeeState(fee_type, 1.0)) == pytest.approx(expected)


def test_multiplier_scales_both_coefs():
    assert coefs(FeeState("quadratic_with_maker_fees", 0.5)) == pytest.approx((0.035, 0.00875))


def test_fee_rounds_up_to_a_hundredth_of_a_cent():
    # 0.0175 * 0.5 * 0.5 * 10 = 0.04375 -> 0.0438
    assert fee_per_fill(0.0175, 0.50, 10) == 0.0438
    assert fee_per_fill(0.0, 0.70, 10) == 0.0


def schedule():
    return FeeSchedule(
        series_changes={"KXS": [(utc(2026, 9, 1), FeeState("quadratic_with_maker_fees", 1.0)),
                                (utc(2026, 12, 1), FeeState("quadratic", 1.0))]},
        event_changes={"KXS-EV1": [(utc(2026, 10, 10), FeeState("quadratic_with_maker_fees", 2.0))]},
        series_current={"KXS": FeeState("quadratic", 1.0), "KXQ": FeeState("quadratic_with_maker_fees", 1.0)},
    )


def test_event_override_beats_series():
    assert schedule().maker_coef("KXS", "KXS-EV1", utc(2026, 10, 20)) == pytest.approx(0.035)


def test_event_override_not_yet_in_force_is_ignored():
    assert schedule().maker_coef("KXS", "KXS-EV1", utc(2026, 10, 1)) == pytest.approx(0.0175)


def test_latest_series_change_at_or_before_t_applies():
    assert schedule().maker_coef("KXS", "KXS-EV2", utc(2026, 12, 2)) == 0.0


def test_series_with_no_change_before_t_uses_current_state():
    assert schedule().maker_coef("KXQ", "KXQ-EV", utc(2026, 10, 20)) == pytest.approx(0.0175)


def test_unknown_series_defaults_to_no_maker_fee():
    assert schedule().maker_coef("KXNEW", "KXNEW-EV", utc(2026, 10, 20)) == 0.0


def test_from_api_reads_three_endpoints_and_skips_margin_types():
    client = FakeClient({
        "/series/fee_changes": {"series_fee_change_arr": [
            {"series_ticker": "KXA", "fee_type": "quadratic_with_maker_fees", "fee_multiplier": 1,
             "scheduled_ts": "2026-09-01T00:00:00Z"},
            {"series_ticker": "KXA", "fee_type": "margin_market_maker_program_fees", "fee_multiplier": 0,
             "scheduled_ts": "2026-09-15T00:00:00Z"}]},
        "/events/fee_changes": {"event_fee_changes": [
            {"event_ticker": "KXA-1", "fee_type_override": "quadratic", "fee_multiplier_override": 1,
             "scheduled_ts": "2026-10-01T00:00:00Z"}]},
        "/series": {"series": [{"ticker": "KXB", "fee_type": "quadratic_with_maker_fees", "fee_multiplier": 1}]},
    })
    s = FeeSchedule.from_api(client)
    assert s.maker_coef("KXA", "KXA-2", utc(2026, 9, 20)) == pytest.approx(0.0175)  # margin row ignored
    assert s.maker_coef("KXA", "KXA-1", utc(2026, 10, 2)) == 0.0                      # event override
    assert s.maker_coef("KXB", "KXB-1", utc(2026, 10, 2)) == pytest.approx(0.0175)   # current state


def test_from_api_skips_rows_with_missing_or_non_numeric_fee_state():
    client = FakeClient({
        "/series/fee_changes": {"series_fee_change_arr": [
            {"series_ticker": "KXA", "fee_type": "quadratic_with_maker_fees", "fee_multiplier": 1,
             "scheduled_ts": "2026-09-01T00:00:00Z"},
            {"series_ticker": "KXA", "fee_type": "quadratic", "fee_multiplier": None,
             "scheduled_ts": "2026-09-15T00:00:00Z"}]},
        "/events/fee_changes": {"event_fee_changes": [
            {"event_ticker": "KXA-1", "fee_type_override": "quadratic", "fee_multiplier_override": "abc",
             "scheduled_ts": "2026-10-01T00:00:00Z"},
            {"event_ticker": "KXA-2", "fee_type_override": "quadratic", "fee_multiplier_override": 1,
             "scheduled_ts": "2026-10-01T00:00:00Z"}]},
        "/series": {"series": [{"ticker": "KXB", "fee_type": "quadratic_with_maker_fees", "fee_multiplier": 1}]},
    })
    s = FeeSchedule.from_api(client)
    assert s.skipped_rows == 2
    assert s.maker_coef("KXA", "KXA-3", utc(2026, 9, 20)) == pytest.approx(0.0175)  # None row skipped
    assert s.maker_coef("KXA", "KXA-1", utc(2026, 10, 2)) == pytest.approx(0.0175)  # "abc" row skipped
    assert s.maker_coef("KXA", "KXA-2", utc(2026, 10, 2)) == 0.0                     # valid override applies
    assert s.maker_coef("KXB", "KXB-1", utc(2026, 10, 2)) == pytest.approx(0.0175)   # current state


def test_from_api_counts_no_skips_on_clean_data():
    client = FakeClient({"/series/fee_changes": {"series_fee_change_arr": []},
                         "/events/fee_changes": {"event_fee_changes": []},
                         "/series": {"series": [{"ticker": "KXB", "fee_type": "quadratic", "fee_multiplier": None}]}})
    s = FeeSchedule.from_api(client)
    assert s.skipped_rows == 0
    assert s.state("KXB", "KXB-1", utc(2026, 10, 2)) == FeeState("quadratic", 1.0)  # /series None multiplier = 1
