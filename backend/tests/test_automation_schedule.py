from datetime import date, datetime, timezone

import pytest

from app.automation.errors import AutomationServiceError
from app.automation.schedule import (
    next_cron,
    parse_cron,
    parse_once_run_at,
    timezone_for,
    upcoming_cron,
)


def test_five_field_cron_lists_ranges_steps_and_sunday_alias():
    cron = parse_cron("*/15 9-10 1,15 * 7")
    assert cron.minutes == {0, 15, 30, 45}
    assert cron.hours == {9, 10}
    assert cron.days == {1, 15}
    assert cron.weekdays == {0}
    assert cron.date_matches(date(2026, 1, 1))
    assert not cron.date_matches(date(2026, 1, 2))


def test_day_and_weekday_use_or_when_both_are_restricted():
    cron = parse_cron("0 0 13 * 1")
    assert cron.date_matches(date(2026, 4, 13))
    assert cron.date_matches(date(2026, 4, 6))
    assert not cron.date_matches(date(2026, 4, 7))
    assert parse_cron("0 0 */2 * 1").date_matches(date(2026, 4, 8)) is False


@pytest.mark.parametrize(
    "expression",
    [
        "* * * *",
        "* * * * * *",
        "60 * * * *",
        "*/0 * * * *",
        "1-0 * * * *",
        "@daily",
    ],
)
def test_invalid_cron_is_rejected(expression):
    with pytest.raises(AutomationServiceError) as caught:
        parse_cron(expression)
    assert caught.value.code == "INVALID_CRON"


def test_shanghai_daily_cron_is_stored_on_the_utc_timeline():
    zone = timezone_for("Asia/Shanghai")
    cron = parse_cron("0 9 * * *")
    after = datetime(2026, 1, 5, 0, 0, tzinfo=timezone.utc)
    assert next_cron(cron, zone, after) == datetime(
        2026, 1, 5, 1, 0, tzinfo=timezone.utc
    )


def test_dst_gap_skips_the_nonexistent_local_minute():
    zone = timezone_for("America/New_York")
    cron = parse_cron("30 2 * * *")
    before_gap = datetime(2026, 3, 7, 8, 0, tzinfo=timezone.utc)
    next_value = next_cron(cron, zone, before_gap)
    assert next_value == datetime(2026, 3, 9, 6, 30, tzinfo=timezone.utc)


def test_dst_fold_emits_both_utc_instants_for_a_repeated_local_minute():
    zone = timezone_for("America/New_York")
    cron = parse_cron("30 1 * * *")
    after = datetime(2026, 10, 31, 12, 0, tzinfo=timezone.utc)
    values = upcoming_cron(cron, zone, after, count=3)
    assert values == [
        datetime(2026, 11, 1, 5, 30, tzinfo=timezone.utc),
        datetime(2026, 11, 1, 6, 30, tzinfo=timezone.utc),
        datetime(2026, 11, 2, 6, 30, tzinfo=timezone.utc),
    ]


def test_cron_without_a_run_in_five_years_is_rejected():
    cron = parse_cron("0 0 31 2 *")
    after = datetime(2026, 1, 1, tzinfo=timezone.utc)
    assert next_cron(cron, timezone_for("UTC"), after) is None


def test_once_offset_must_match_timezone_and_rejects_gap():
    zone = timezone_for("America/New_York")
    dst = parse_once_run_at("2026-11-01T01:30:00-04:00", zone)
    standard = parse_once_run_at("2026-11-01T01:30:00-05:00", zone)
    assert dst == datetime(2026, 11, 1, 5, 30, tzinfo=timezone.utc)
    assert standard == datetime(2026, 11, 1, 6, 30, tzinfo=timezone.utc)

    with pytest.raises(AutomationServiceError) as caught:
        parse_once_run_at("2026-03-08T02:30:00-05:00", zone)
    assert caught.value.code == "INVALID_RUN_AT"

    with pytest.raises(AutomationServiceError):
        parse_once_run_at(
            "2026-01-05T09:00:00+00:00",
            timezone_for("Asia/Shanghai"),
        )
