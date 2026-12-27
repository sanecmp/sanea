"""Calendar reports use one timeline for the chart and totals."""

from collections.abc import Callable
from datetime import UTC, date, datetime, time, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from django.utils import timezone
from sanelib.protocol import (
    ActivityBatch,
    Actor,
    ApplicationIdentity,
    ApplicationSnapshot,
    ObservationSource,
    SessionSnapshot,
)

from sanea.core.models import Account, ApplicationRun, Computer, Person
from sanea.core.services.activity_report import build_activity_report
from sanea.core.services.client_activity import store_activity_batch


@pytest.fixture
def report_account() -> Account:
    return Computer.objects.create(hostname="sandbox", status="allowed").accounts.create(uid=1001, mode="observe")

@pytest.mark.parametrize(("day", "hours"), [(date(2026, 3, 29), 23), (date(2026, 10, 25), 25)])
def test_local_calendar_day(report_account: Account, day: date, hours: int) -> None:
    zone = ZoneInfo("Europe/Berlin")
    tomorrow = day + timedelta(days=1)
    lower = int(datetime.combine(day, time.min, zone).timestamp())
    upper = int(datetime.combine(tomorrow, time.min, zone).timestamp())
    run = SessionSnapshot(
        ident=uuid4(), revision=1, started=lower - 1, observed_at=upper + 1,
        segments=((lower - 1, upper + 1),), sess_ident="one",
    )
    store_activity_batch(report_account, ActivityBatch(records=(run,)))

    with timezone.override(zone):
        report = build_activity_report(Account.objects.all(), day, tomorrow)

    assert report.timeline.screen_time == hours * 3_600
    assert report.session_count == 0
    assert report.timeline.people[None] == (3_600,) * hours
    assert report.timeline.boundaries == tuple(range(lower, upper + 1, 3_600))

@timezone.override("UTC")
def test_overnight_usage_and_late_completion(report_account: Account) -> None:
    midnight = int(datetime(2026, 10, 2, tzinfo=UTC).timestamp())
    lower, upper = midnight - 1_800, midnight + 5_400
    session = SessionSnapshot(
        ident=uuid4(), revision=1, started=lower, observed_at=upper, segments=((lower, upper),), sess_ident="one",
    )
    application = ApplicationSnapshot(
        ident=uuid4(), revision=1, started=lower, observed_at=upper, segments=((lower, midnight + 60),),
        exe="/demo", prc_name="demo", observed_via=ObservationSource.PROCESS,
    )
    store_activity_batch(report_account, ActivityBatch(records=(session, application)))
    accounts = Account.objects.all()
    first, second, third = date(2026, 10, 1), date(2026, 10, 2), date(2026, 10, 3)
    report = build_activity_report(accounts, first, third)
    later = build_activity_report(accounts, second, third)
    earlier = build_activity_report(accounts, first, second)

    assert report.timeline.people[None] == (1_800, 5_400)
    assert earlier.timeline.people[None] == (0,) * 23 + (1_800,)
    assert later.timeline.people[None] == (3_600, 1_800) + (0,) * 22
    assert report.timeline.screen_time == earlier.timeline.screen_time + later.timeline.screen_time == 7_200
    assert report.session_count == earlier.session_count == 1
    assert later.session_count == 0
    before, = earlier.timeline.account_applications[report_account.pk]
    after, = later.timeline.account_applications[report_account.pk]
    assert before.launches == 1
    assert before.last_used == midnight - 1
    assert after.launches == 0
    assert after.last_used == midnight + 60
    assert after.duration == 60

    ended = session.model_copy(update={"revision": 2, "finished": upper, "actor": Actor.USER})
    store_activity_batch(report_account, ActivityBatch(records=(ended,)))
    completed = build_activity_report(accounts, second, third)

    assert completed == later

@timezone.override("UTC")
def test_parallel_devices_add_usage_but_do_not_add_application_time(report_account: Account) -> None:
    person = Person.objects.create(name="Synthetic")
    report_account.person = person
    report_account.save()
    other = Computer.objects.create(hostname="other", status="allowed").accounts.create(
        uid=1001, mode="observe", person=person,
    )
    started = int(datetime(2026, 10, 1, 12, tzinfo=UTC).timestamp())

    for account in (report_account, other):
        session = SessionSnapshot(
            ident=uuid4(), revision=1, started=started, observed_at=started + 3_600, sess_ident="one",
            segments=((started, started + 3_600),),
        )
        application = ApplicationSnapshot(
            ident=uuid4(), revision=1, started=started, observed_at=started + 3_600, exe="/game", prc_name="game",
            observed_via=ObservationSource.PROCESS, segments=((started, started + 120),),
            application=ApplicationIdentity(ident=f"game:{account.pk}", name="Game"),
        )
        store_activity_batch(account, ActivityBatch(records=(session, application)))

    report = build_activity_report(Account.objects.all(), date(2026, 10, 1), date(2026, 10, 2))

    assert report.timeline.screen_time == sum(report.timeline.people[person.pk]) == 7_200
    assert [items[0].duration for items in report.timeline.account_applications.values()] == [120, 120]
    assert report.timeline.people[person.pk][12] == 7_200

@timezone.override("UTC")
def test_sleep_clock_rollback_and_stale_delivery(report_account: Account) -> None:
    started = int(datetime(2026, 10, 1, 12, tzinfo=UTC).timestamp())
    segments = ((started, started + 600), (started, started + 600), (started + 3_600, started + 4_800))
    session = SessionSnapshot(
        ident=uuid4(), revision=8, started=started, observed_at=started + 4_800, segments=segments, sess_ident="one",
    )
    application = ApplicationSnapshot(
        ident=uuid4(), revision=8, started=started, observed_at=started + 4_800, segments=segments,
        exe="/demo", prc_name="demo", observed_via=ObservationSource.PROCESS,
    )
    runs = (session, application)
    late = tuple(run.model_copy(update={"revision": 7, "segments": segments[:2]}) for run in runs)
    store_activity_batch(report_account, ActivityBatch(records=runs))
    store_activity_batch(report_account, ActivityBatch(records=late))
    report = build_activity_report(Account.objects.all(), date(2026, 10, 1), date(2026, 10, 2))

    usage, = report.timeline.account_applications[report_account.pk]
    assert report.timeline.screen_time == usage.duration == 2_400
    assert usage.last_used == started + 4_800
    assert report.timeline.people[None] == (0,) * 12 + (1_200, 1_200) + (0,) * 10

def test_report_groups_semantic_ids_not_shared_interpreters_or_helper_paths(
    report_account: Account, activity_run_create: Callable[..., None],
) -> None:
    account = report_account
    started = int(datetime(2026, 10, 1, 12, tzinfo=UTC).timestamp())
    activity_run_create(account, kind="prc", started=started, finished=started + 60, duration=60,
                        prc_name="steamwebhelper", exe="/steam/steamwebhelper",
                        application={"ident": "steam:client", "name": "Steam"})
    activity_run_create(account, kind="prc", started=started + 60, finished=started + 120, duration=60,
                        prc_name="steam", exe="/steam/steam", application={"ident": "steam:client", "name": "Steam"})
    activity_run_create(account, kind="prc", started=started + 120, finished=started + 180, duration=60,
                        prc_name="gjs-console", exe="/usr/bin/gjs-console",
                        application={"ident": "gjs:/apps/maps.js", "name": "Maps"})
    activity_run_create(account, kind="prc", started=started + 180, finished=started + 240, duration=60,
                        prc_name="gjs-console", exe="/usr/bin/gjs-console",
                        application={"ident": "gjs:/apps/weather.js", "name": "Weather"})

    report = build_activity_report(Account.objects.filter(pk=account.pk), date(2026, 10, 1), date(2026, 10, 2))
    by_id = {usage.app_id: usage for usage in report.timeline.account_applications[account.pk]}

    assert len(by_id) == 3
    assert by_id["steam:client"].duration == 120
    assert by_id["steam:client"].launches == 2
    assert by_id["steam:client"].name == "Steam"
    assert {item.app_name for item in by_id.values()} == {"Steam", "Maps", "Weather"}
    assert ApplicationRun.objects.filter(prc_name="steamwebhelper", exe="/steam/steamwebhelper").count() == 1

def test_report_rejects_invalid_bounds(report_account: Account) -> None:
    accounts = type(report_account).objects.all()

    with pytest.raises(ValueError, match="till must be later than since"):
        build_activity_report(
            accounts,
            date(2026, 10, 2),
            date(2026, 10, 2),
        )

@pytest.mark.parametrize("updates_first", [False, True])
@timezone.override("UTC")
def test_late_name_updates_relabel_an_active_and_completed_run(
    report_account: Account, client_activity: ActivityBatch, updates_first: bool,
) -> None:
    source = client_activity.records[1]
    started = int(datetime(2026, 10, 1, 23, 59, tzinfo=UTC).timestamp())
    start = source.model_copy(update={
        "started": started, "observed_at": started, "revision": 1, "finished": None, "actor": None, "segments": (),
        "application": ApplicationIdentity(ident="steam:game:440", name="Steam game 440"),
    })
    update = start.model_copy(update={
        "revision": 2, "application": ApplicationIdentity(ident="steam:game:440", name="Team Fortress 2"),
    })
    records = (update, start) if updates_first else (start, update)

    for record in records:
        store_activity_batch(report_account, ActivityBatch(records=(record,)))

    accounts = Account.objects.filter(pk=report_account.pk)
    active = build_activity_report(accounts, date(2026, 10, 1), date(2026, 10, 2))

    running, = active.timeline.account_applications[report_account.pk]
    assert running.name == "Team Fortress 2"
    assert running.launches == 1
    assert running.duration is None
    assert running.last_used == started

    ended = update.model_copy(update={
        "revision": 3, "actor": Actor.USER, "finished": started + 180, "observed_at": started + 180,
        "segments": ((started + 30, started + 180),),
    })
    store_activity_batch(report_account, ActivityBatch(records=(ended,)))
    completed = build_activity_report(accounts, date(2026, 10, 1), date(2026, 10, 3))
    after_midnight = build_activity_report(accounts, date(2026, 10, 2), date(2026, 10, 3))

    total, = completed.timeline.account_applications[report_account.pk]
    later, = after_midnight.timeline.account_applications[report_account.pk]
    assert total.name == later.name == "Team Fortress 2"
    assert total.duration == 150
    assert total.launches == 1
    assert later.duration == 120
    assert later.launches == 0
    assert total.last_used == later.last_used == started + 180
    assert ApplicationRun.objects.get().prc_name == source.prc_name

@pytest.mark.parametrize("duration", [0, 3_137])
def test_report_distinguishes_pending_duration_from_completed_zero(
    report_account: Account, client_activity: ActivityBatch, duration: int,
) -> None:
    source = client_activity.records[1]
    pending = source.model_copy(update={"revision": 1, "finished": None, "actor": None, "segments": ()})
    store_activity_batch(report_account, ActivityBatch(records=(pending,)))
    accounts = Account.objects.filter(pk=report_account.pk)
    since, till = date(2026, 10, 1), date(2026, 10, 2)
    pending_report = build_activity_report(accounts, since, till)

    usage, = pending_report.timeline.account_applications[report_account.pk]
    assert usage.duration is None
    assert usage.launches == 1

    completed = source if duration else source.model_copy(update={"segments": ()})
    store_activity_batch(report_account, ActivityBatch(records=(completed,)))
    completed_report = build_activity_report(accounts, since, till)

    usage, = completed_report.timeline.account_applications[report_account.pk]
    assert usage.duration == duration
    assert usage.launches == 1
    assert ApplicationRun.objects.count() == 1

def test_report_keeps_completed_duration_when_another_launch_is_pending(
    report_account: Account, client_activity: ActivityBatch,
) -> None:
    store_activity_batch(report_account, client_activity)
    pending = client_activity.records[1].model_copy(update={
        "ident": uuid4(), "actor": None, "finished": None, "segments": (),
    })
    store_activity_batch(report_account, ActivityBatch(records=(pending,)))
    report = build_activity_report(Account.objects.all(), date(2026, 10, 1), date(2026, 10, 2))

    usage, = report.timeline.account_applications[report_account.pk]
    assert usage.duration == 3137
    assert usage.launches == 2
    assert usage.last_used == client_activity.records[1].segments[-1][1]
    assert usage.run_id == ApplicationRun.objects.get(ident=pending.ident).pk

def test_report_groups_all_runs_by_account_and_application_identity(
    activity_run_create: Callable[..., None],
) -> None:
    computer = Computer.objects.create(hostname="synthetic-groups", status="allowed")
    account = Account.objects.create(computer=computer, uid=1001, mode="observe")
    other_account = Account.objects.create(computer=computer, uid=1002, mode="observe")
    started = int(datetime(2026, 10, 1, 12, tzinfo=UTC).timestamp())
    steam = {"ident": "steam:client", "name": "Steam"}
    activity_run_create(
        account, kind="prc", started=started, finished=started + 60, duration=60,
        application={"ident": "steam:game:440", "name": "Steam"},
    )

    for index in range(12):
        moment = started + (index + 1) * 120
        activity_run_create(
            account, kind="prc", started=moment, finished=moment + 60,
            duration=60, prc_name="steamwebhelper", application=steam,
        )

    activity_run_create(
        other_account, kind="prc", started=started + 3_600, finished=started + 3_720,
        duration=120, prc_name="steam", application=steam,
    )

    report = build_activity_report(Account.objects.all(), date(2026, 10, 1), date(2026, 10, 2))

    client, game = report.timeline.account_applications[account.pk]
    other_client, = report.timeline.account_applications[other_account.pk]
    assert client.app_id == other_client.app_id == "steam:client"
    assert client.launches == 12
    assert client.duration == 720
    assert client.last_used == started + 12 * 120 + 60
    assert other_client.launches == 1
    assert other_client.duration == 120
    assert game.app_id == "steam:game:440"
    assert game.launches == 1

@timezone.override("UTC")
def test_concurrent_launches_count_once_per_session_and_keep_clock_repeats(report_account: Account) -> None:
    start = int(datetime(2026, 10, 1, tzinfo=UTC).timestamp())
    session = uuid4()
    runs = tuple(
        ApplicationSnapshot(
            ident=uuid4(), revision=1, session_ident=login, started=start + intervals[0][0],
            observed_at=start + 900, exe="/game", prc_name="game", observed_via=ObservationSource.PROCESS,
            segments=tuple((start + lower, start + upper) for lower, upper in intervals),
        )
        for login, intervals in (
            (session, [(-60, 600), (300, 360)]),
            (session, [(120, 384), (540, 660)]),
            (uuid4(), [(120, 180)]),
            (None, [(120, 180)]),
        )
    )
    store_activity_batch(report_account, ActivityBatch(records=runs))

    report = build_activity_report(Account.objects.all(), date(2026, 10, 1), date(2026, 10, 2))

    usage, = report.timeline.account_applications[report_account.pk]
    assert usage.duration == 660 + 60 + 60 + 60
    assert usage.launches == 3
    assert usage.last_used == start + 660
