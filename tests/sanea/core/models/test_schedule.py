"""Shared weekly schedules and per-interval application limits."""

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError

from sanea.core.models import Account, AccountMode, Application, AppLimit, Computer, Interval, Schedule


def test_accounts_share_a_schedule_without_owning_it() -> None:
    schedule = Schedule.objects.create(name="Shared")
    interval = schedule.intervals.create(weekdays=127, since=0, till=1440)

    for hostname in ("home", "study"):
        computer = Computer.objects.create(hostname=hostname)
        computer.accounts.create(uid=1001, login="alex", name="Alex", mode=AccountMode.RESTRICT, schedule=schedule)

    interval.max_duration = 1800
    interval.save()

    assert [
        account.schedule.build_client_config().intervals[0].max_duration for account in schedule.accounts.all()
    ] == [1800, 1800]

    with pytest.raises(ProtectedError, match=r"Account.schedule"):
        schedule.delete()

    with pytest.raises(IntegrityError, match="core_account_valid_mode"), transaction.atomic():
        Account.objects.filter(schedule=schedule).update(schedule=None)

def test_schedule_publishes_only_enabled_limits_and_keeps_unrestricted_hours() -> None:
    schedule = Schedule.objects.create(name="School")
    morning = schedule.intervals.create(
        weekdays=65, since=0, till=720, max_sessions=2, max_duration=901, break_duration=61,
    )
    evening = schedule.intervals.create(
        weekdays=127, since=720, till=1440, quotas_enabled=False, max_sessions=0, max_duration=0, break_duration=60,
    )
    schedule.intervals.create(weekdays=1, since=0, till=720, enabled=False)
    browser = Application.objects.create(name="Browser")
    editor = Application.objects.create(name="Editor")
    morning.apps.create(application=browser, max_time=0)
    morning.apps.create(application=editor, max_launches=0, enabled=False)
    evening.apps.create(application=browser, max_time=0)

    config = schedule.build_client_config()
    limited, free = config.intervals
    quota, = limited.apps

    assert config.ident == schedule.pk
    assert (limited.ident, limited.weekdays, limited.since, limited.till) == (morning.pk, (0, 6), 0, 720)
    assert (limited.max_sessions, limited.max_duration, limited.break_duration) == (2, 901, 61)
    assert (quota.application, quota.max_time, quota.max_launches) == (browser.pk, 0, None)
    assert (free.ident, free.weekdays, free.since, free.till) == (evening.pk, tuple(range(7)), 720, 1440)
    assert (free.max_sessions, free.max_duration, free.break_duration, free.apps) == (None, None, 0, ())

def test_overlap_requires_a_shared_day_and_enabled_intervals() -> None:
    schedule = Schedule.objects.create(name="Week")
    first = schedule.intervals.create(weekdays=3, since=480, till=720)
    first.full_clean()
    candidate = Interval(schedule=schedule, weekdays=6, since=720, till=780)
    candidate.full_clean()
    candidate.since = 719

    with pytest.raises(ValidationError, match="overlap"):
        candidate.full_clean()

    candidate.enabled = False
    candidate.full_clean()
    candidate.enabled = True
    candidate.weekdays = 4
    candidate.full_clean()

def test_database_checks_weekday_mask_and_minute_bounds() -> None:
    schedule = Schedule.objects.create(name="Week")

    for mask in (0, 128):

        with pytest.raises(IntegrityError, match="core_interval_weekdays_valid"), transaction.atomic():
            schedule.intervals.create(weekdays=mask, since=0, till=1440)

    for since, till in ((30, 30), (31, 30), (0, 1441)):

        with pytest.raises(IntegrityError, match="core_interval_bounds_valid"), transaction.atomic():
            schedule.intervals.create(weekdays=1, since=since, till=till)

def test_application_needs_one_budget_per_interval() -> None:
    schedule = Schedule.objects.create(name="Week")
    interval = schedule.intervals.create(weekdays=127, since=0, till=1440)
    application = Application.objects.create(name="Game")
    limit = AppLimit(interval=interval, application=application)

    with pytest.raises(ValidationError, match="maximum launches"):
        limit.full_clean()

    with pytest.raises(IntegrityError, match="core_app_limit_has_quota"), transaction.atomic():
        limit.save()

    interval.apps.create(application=application, max_launches=0)

    with pytest.raises(IntegrityError, match="UNIQUE"), transaction.atomic():
        interval.apps.create(application=application, max_time=600)
