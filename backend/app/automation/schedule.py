from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.automation.errors import AutomationServiceError

UTC = timezone.utc
_DIGITS = re.compile(r"^\d+$")


def timezone_for(name: str) -> ZoneInfo:
    normalized = name.strip()
    if not normalized:
        raise AutomationServiceError(
            422, "INVALID_TIMEZONE", "timezone must not be blank"
        )
    try:
        return ZoneInfo(normalized)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise AutomationServiceError(
            422,
            "INVALID_TIMEZONE",
            "timezone must be a valid IANA name",
        ) from exc


def parse_once_run_at(value: str, zone: ZoneInfo) -> datetime:
    if not value or not value.strip():
        raise AutomationServiceError(
            422,
            "INVALID_RUN_AT",
            "a one-time automation requires run_at",
        )
    try:
        supplied = datetime.fromisoformat(value.strip())
    except ValueError as exc:
        raise AutomationServiceError(
            422,
            "INVALID_RUN_AT",
            "run_at must be an ISO 8601 timestamp with a UTC offset",
        ) from exc
    if supplied.utcoffset() is None:
        raise AutomationServiceError(
            422,
            "INVALID_RUN_AT",
            "run_at must include a UTC offset",
        )

    instant = supplied.astimezone(UTC)
    local = instant.astimezone(zone)
    if local.replace(tzinfo=None) != supplied.replace(tzinfo=None):
        raise AutomationServiceError(
            422,
            "INVALID_RUN_AT",
            "run_at offset does not match the selected timezone",
        )
    if local.utcoffset() != supplied.utcoffset():
        raise AutomationServiceError(
            422,
            "INVALID_RUN_AT",
            "run_at offset does not match the selected timezone",
        )
    return instant


def stored_utc(value: datetime) -> datetime:
    normalized = (
        value.replace(tzinfo=UTC)
        if value.tzinfo is None
        else value.astimezone(UTC)
    )
    return normalized.replace(tzinfo=None)


@dataclass(frozen=True)
class ParsedCron:
    minutes: frozenset[int]
    hours: frozenset[int]
    days: frozenset[int]
    months: frozenset[int]
    weekdays: frozenset[int]
    day_wildcard: bool
    weekday_wildcard: bool
    expression: str

    def date_matches(self, candidate: date) -> bool:
        if candidate.month not in self.months:
            return False
        day_match = candidate.day in self.days
        cron_weekday = (candidate.weekday() + 1) % 7
        weekday_match = cron_weekday in self.weekdays
        if self.day_wildcard and self.weekday_wildcard:
            return True
        if self.day_wildcard:
            return weekday_match
        if self.weekday_wildcard:
            return day_match
        return day_match or weekday_match


def parse_cron(expression: str) -> ParsedCron:
    if expression is None or not expression.strip():
        raise AutomationServiceError(
            422,
            "INVALID_CRON",
            "a recurring automation requires a five-field cron",
        )
    fields = expression.strip().split()
    if len(fields) != 5:
        raise AutomationServiceError(
            422,
            "INVALID_CRON",
            "cron must contain minute hour day month weekday",
        )
    minute, minute_wildcard = _parse_field(
        fields[0], minimum=0, maximum=59, label="minute"
    )
    hour, hour_wildcard = _parse_field(
        fields[1], minimum=0, maximum=23, label="hour"
    )
    day, day_wildcard = _parse_field(
        fields[2], minimum=1, maximum=31, label="day of month"
    )
    month, month_wildcard = _parse_field(
        fields[3], minimum=1, maximum=12, label="month"
    )
    weekday, weekday_wildcard = _parse_field(
        fields[4],
        minimum=0,
        maximum=7,
        label="weekday",
        sunday_alias=True,
    )
    del minute_wildcard, hour_wildcard, month_wildcard
    return ParsedCron(
        minutes=frozenset(minute),
        hours=frozenset(hour),
        days=frozenset(day),
        months=frozenset(month),
        weekdays=frozenset(weekday),
        day_wildcard=day_wildcard,
        weekday_wildcard=weekday_wildcard,
        expression=" ".join(fields),
    )


def _parse_field(
    field: str,
    *,
    minimum: int,
    maximum: int,
    label: str,
    sunday_alias: bool = False,
) -> tuple[set[int], bool]:
    if not field:
        raise _cron_error(label)
    wildcard = field == "*"
    values: set[int] = set()
    for part in field.split(","):
        if not part:
            raise _cron_error(label)
        base, separator, step_text = part.partition("/")
        if separator and (not step_text or not _DIGITS.fullmatch(step_text)):
            raise _cron_error(label)
        step = int(step_text) if separator else 1
        if step <= 0:
            raise _cron_error(label)

        if base == "*":
            start, end = minimum, maximum
        elif "-" in base:
            bounds = base.split("-")
            if len(bounds) != 2:
                raise _cron_error(label)
            start, end = (_field_number(item, label) for item in bounds)
        else:
            start = _field_number(base, label)
            end = maximum if separator else start
        if start < minimum or end > maximum or start > end:
            raise _cron_error(label)
        for value in range(start, end + 1, step):
            values.add(_normalize_value(value, sunday_alias))
    if not values:
        raise _cron_error(label)
    return values, wildcard


def _field_number(value: str, label: str) -> int:
    if not _DIGITS.fullmatch(value):
        raise _cron_error(label)
    return int(value)


def _normalize_value(value: int, sunday_alias: bool) -> int:
    return 0 if sunday_alias and value == 7 else value


def _cron_error(label: str) -> AutomationServiceError:
    return AutomationServiceError(
        422,
        "INVALID_CRON",
        f"cron {label} field is invalid",
    )


def next_cron(
    cron: ParsedCron, zone: ZoneInfo, after: datetime
) -> datetime | None:
    if after.tzinfo is None:
        normalized_after = after.replace(tzinfo=UTC)
    else:
        normalized_after = after.astimezone(UTC)
    try:
        horizon = normalized_after.replace(
            year=normalized_after.year + 5
        )
    except ValueError:
        # February 29 plus five years is February 28.
        horizon = normalized_after.replace(
            year=normalized_after.year + 5, day=28
        )
    start_date = normalized_after.astimezone(zone).date() - timedelta(days=1)
    end_date = horizon.astimezone(zone).date() + timedelta(days=1)
    candidate_date = start_date
    while candidate_date <= end_date:
        if not cron.date_matches(candidate_date):
            candidate_date += timedelta(days=1)
            continue
        candidates: set[datetime] = set()
        for hour in sorted(cron.hours):
            for minute in sorted(cron.minutes):
                local_wall = datetime.combine(
                    candidate_date, time(hour=hour, minute=minute)
                )
                for fold in (0, 1):
                    aware = local_wall.replace(tzinfo=zone, fold=fold)
                    instant = aware.astimezone(UTC)
                    round_trip = instant.astimezone(zone)
                    if round_trip.replace(tzinfo=None) != local_wall:
                        continue
                    if normalized_after < instant <= horizon:
                        candidates.add(instant)
        if candidates:
            return min(candidates)
        candidate_date += timedelta(days=1)
    return None


def upcoming_cron(
    cron: ParsedCron,
    zone: ZoneInfo,
    after: datetime,
    *,
    count: int,
) -> list[datetime]:
    values: list[datetime] = []
    cursor = after
    for _ in range(count):
        candidate = next_cron(cron, zone, cursor)
        if candidate is None:
            break
        values.append(candidate)
        cursor = candidate
    return values
