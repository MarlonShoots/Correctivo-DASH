from datetime import date

from export_aps_breaker_live import classify_reason, day_windows, summarize_reasons


def test_classify_reason_accepts_only_configured_aps_knife_failures():
    assert classify_reason("Breaker 1 knife failure") == "Breaker A"
    assert classify_reason(" breaker 2 KNIFE failure ") == "Breaker B"
    assert classify_reason("Breaker 1 Apply Conveyor") is None


def test_summarize_reasons_aggregates_breaker_knife_failures():
    summary = summarize_reasons([
        {"reason": "Breaker 1 knife failure", "minutes": 12.4, "frequency": 3},
        {"reason": "Breaker 1 knife failure", "minutes": 0.6, "frequency": 1},
        {"reason": "Breaker 2 knife failure", "minutes": 8, "frequency": 2},
        {"reason": "Breaker 2 Apply Conveyor", "minutes": 50, "frequency": 9},
    ])

    assert summary == {
        "Breaker A": {"minutes": 13.0, "frequency": 4},
        "Breaker B": {"minutes": 8.0, "frequency": 2},
    }


def test_day_windows_uses_the_operational_day_boundaries():
    windows = day_windows(date(2026, 10, 8), date(2026, 10, 9))

    assert windows[0][0:2] == ("2026-10", date(2026, 10, 8))
    assert windows[0][2].isoformat() == "2026-10-07T23:00:00"
    assert windows[1][3].isoformat() == "2026-10-09T23:00:00"