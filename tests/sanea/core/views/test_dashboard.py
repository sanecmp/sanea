"""Tests for the parent dashboard."""

import json
from collections.abc import Callable
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest
from django.test import Client
from django.utils import timezone
from etc.templatetags.etc_misc import staticv
from sanelib.protocol import ActivityBatch
from time_machine import TimeMachineFixture

from sanea import __version__
from sanea.core.models import Account, Application, AppLimit, Computer, Person, Schedule, User
from sanea.core.services.client_activity import store_activity_batch


def read_chart(content: str, identifier: str) -> dict[str, object]:
    """Read the serialized chart delivered to the browser."""
    payload = content.split(f"<script id=\"{identifier}\" type=\"application/json\">")[1]
    serialized = payload.split("</script>", maxsplit=1)[0]
    return json.loads(serialized)

@pytest.mark.parametrize(
    "request_options",
    [
        {},
        {"HTTP_HX_REQUEST": "true", "HTTP_HX_TRIGGER": "activity-usage"},
        {"HTTP_HX_REQUEST": "true", "HTTP_HX_TRIGGER": "activity-filter"},
    ],
    ids=["page", "refresh", "filter"],
)
def test_dashboard_requires_authenticated_management_user(
    request_client: Callable[..., Client],
    user_create: Callable[..., User],
    request_options: dict[str, str], url_sign_in: str, url_dashboard: str, url_admin_index: str,
) -> None:
    anonymous_response = request_client().get(url_dashboard, **request_options)
    regular_user = user_create()
    regular_response = request_client(user=regular_user).get(url_dashboard, **request_options)

    assert anonymous_response.status_code == 302
    assert anonymous_response.url.startswith(url_sign_in)
    assert url_admin_index not in anonymous_response.url
    assert regular_response.status_code == 403

def test_dashboard_uses_local_layout_without_duplicate_navigation(
    request_client: Callable[..., Client], user_create: Callable[..., User], url_computers: str, url_dashboard: str,
) -> None:
    client = request_client(user=user_create(attributes={"is_staff": True}))

    response = client.get(url_dashboard)
    content = response.content.decode()

    assert response.status_code == 200
    assert content.count("<span>Activity</span>") == 1
    assert "<span>Statistics</span>" not in content
    assert content.count(staticv("sanea/favicon.svg")) == 2
    assert staticv("sanea/app.css") in content
    assert staticv("sanea/htmx.min.js") in content
    assert staticv("sanea/js/period-picker.js") in content
    assert staticv("sanea/js/activity-charts.js") in content
    assert staticv("sanea/js/quick-limit.js") in content
    navigation = content.split("<nav ", 1)[1].split("</nav>", 1)[0]
    assert navigation.count("<a ") == 3
    assert "<span>Users</span>" in navigation
    assert "<span>Computers</span>" in navigation
    assert "https://" not in content
    assert f"sanea {__version__}" in content
    assert "Connect your first computer" in content
    assert f"{url_computers}?registration=1" in content
    assert "hx-history=\"false\"" in content
    assert "hx-trigger=\"every 60s [!document.hidden]\"" in content
    assert "hx-include=\"#activity-filter\"" in content

def test_dashboard_places_empty_cards_last_for_selected_day(
    request_client: Callable[..., Client], user_create: Callable[..., User], computer_record: Computer,
    activity_run_create: Callable[..., None], url_dashboard: str,
) -> None:
    client = request_client(user=user_create(attributes={"is_staff": True}))
    url = url_dashboard
    guest = computer_record.accounts.get()
    guest.login = "a-guest"
    guest.save(update_fields=("login", "updated"))
    apps = computer_record.accounts.create(uid=2001, login="b-apps", mode="observe")
    sessions = computer_record.accounts.create(uid=2002, login="c-sessions", mode="observe")
    started = int(datetime(2026, 3, 10, 12, tzinfo=UTC).timestamp())
    activity_run_create(guest, started=started - 86400, finished=started - 86340, duration=60)
    activity_run_create(apps, kind="application", started=started, finished=started + 60, duration=60)
    activity_run_create(sessions, started=started, finished=started + 120, duration=120)

    with timezone.override(UTC):
        today = client.get(url, {"day": "2026-03-10"})
        previous = client.get(url, {"day": "2026-03-09"}, HTTP_HX_REQUEST="true", HTTP_HX_TRIGGER="activity-usage")

    cards = today.content.decode().split("class=\"reports\">", 1)[1]
    assert cards.index(apps.login) < cards.index(sessions.login) < cards.index(guest.login)
    cards = previous.content.decode().split("class=\"reports\">", 1)[1]
    assert cards.index(guest.login) < cards.index(apps.login) < cards.index(sessions.login)

def test_dashboard_distinguishes_application_limits_on_the_same_weekdays(
    request_client: Callable[..., Client], user_create: Callable[..., User], computer_record: Computer,
    activity_run_create: Callable[..., None], schedule_record: Schedule, url_dashboard: str,
) -> None:
    client = request_client(user=user_create(attributes={"is_staff": True}))
    account = computer_record.accounts.get()
    account.schedule = schedule_record
    account.mode = "restrict"
    account.save()
    morning = schedule_record.intervals.create(weekdays=16, since=480, till=720)
    morning.apps.create(application=Application.objects.get(), max_time=900)
    started = int(datetime(2026, 3, 13, 9, tzinfo=UTC).timestamp())
    activity_run_create(
        account, kind="application", started=started, finished=started + 60, duration=60, prc_name="browser",
    )

    with timezone.override(UTC):
        content = client.get(url_dashboard, {"day": "2026-03-13"}).content.decode()

    assert "Fri · 08:00–12:00: 15 min" in content
    assert "Fri · 15:00–20:00: 1 h 0 min" in content
    assert "Last used: 13.03 09:01" in content

def test_long_application_list_keeps_five_largest_durations_and_links_all_runs(
    request_client: Callable[..., Client], user_create: Callable[..., User], computer_record: Computer,
    activity_run_create: Callable[..., None], url_dashboard: str, url_quick_limit: Callable[[int, int], str],
) -> None:
    client = request_client(user=user_create(attributes={"is_staff": True}))
    account = computer_record.accounts.get()
    now = int(timezone.now().timestamp())
    url = url_dashboard

    for minutes in range(1, 6):
        activity_run_create(
            account, kind="application", started=now - minutes * 60, finished=now,
            duration=minutes * 60, prc_name=f"app-{minutes}",
        )

    assert "data-all-apps" not in client.get(url).content.decode()
    activity_run_create(account, kind="application", started=now - 360, finished=now, duration=360, prc_name="app-6")
    content = client.get(url).content.decode()
    preview, full = content.split("class=\"app-list\"", 1)

    assert "All applications (6)" in preview
    assert preview.count("data-quick-limit=") == 5
    assert "app-1" not in preview
    assert preview.index("app-6") < preview.index("app-2")
    assert full.count("data-quick-limit=") == 6
    run = account.applicationrun_set.get(prc_name="app-1")
    assert url_quick_limit(account.pk, run.pk) in full

def test_first_quick_limit_is_explicit_atomic_and_repeatable(
    request_client: Callable[..., Client], user_create: Callable[..., User], computer_record: Computer,
    client_activity: ActivityBatch, url_quick_limit: Callable[[int, int], str],
) -> None:
    account = computer_record.accounts.get()
    store_activity_batch(account, client_activity)
    run = account.applicationrun_set.get()
    url = url_quick_limit(account.pk, run.pk)
    client = request_client(user=user_create(attributes={"is_staff": True}))
    draft = client.get(url).json()
    application, = draft["applications"]
    assert draft["daily"]
    assert draft["mode"] == "observe"
    assert not draft["schedule_name"]
    payload = {
        "version": draft["version"], "interval": "", "application": "", "minutes": "30",
        "detections": json.dumps(application["detections"]),
    }

    for update in (
        {"minutes": "0"}, {"minutes": "-1"}, {"minutes": "0.5"}, {"minutes": "100000000"},
        {"detections": "[]"}, {"detections": "[{\"exe\":\"[\",\"exe_match\":\"regex\"}]"},
        {"application": "999"}, {"interval": "999"},
    ):
        assert client.post(url, {**payload, **update}).status_code == 400

    assert not Schedule.objects.exists()
    assert not Application.objects.exists()
    assert client.post(url, payload).json() == {"ok": True}
    account.refresh_from_db()
    assert account.mode == "restrict"
    interval = account.schedule.intervals.get()
    assert (interval.weekdays, interval.since, interval.till) == (127, 0, 1440)
    assert interval.max_sessions is None
    assert interval.max_duration is None
    assert interval.break_duration == 0
    quota = interval.apps.get()
    assert quota.max_time == 1800
    assert quota.max_launches is None
    assert quota.application.detections.get().prc_name == run.prc_name
    assert client.post(url, payload).status_code == 409

    current = client.get(url).json()
    payload.update(version=current["version"], interval=f"{interval.pk}", application=f"{quota.application_id}")
    assert client.post(url, payload).json() == {"ok": True}
    assert Application.objects.count() == Schedule.objects.count() == AppLimit.objects.count() == 1
    assert computer_record.configs.count() == 1

def test_quick_limit_requires_full_match_and_unambiguous_selection(
    request_client: Callable[..., Client], user_create: Callable[..., User], computer_record: Computer,
    client_activity: ActivityBatch, schedule_record: Schedule, url_quick_limit: Callable[[int, int], str],
) -> None:
    account = computer_record.accounts.get()
    account.schedule = schedule_record
    account.save()
    store_activity_batch(account, client_activity)
    run = account.applicationrun_set.get()
    client = request_client(user=user_create(attributes={"is_staff": True}))
    url = url_quick_limit(account.pk, run.pk)
    browser = Application.objects.get()
    browser.detections.create(
        prc_name=run.prc_name, prc_name_match="exact", wnd_title="Lesson", wnd_title_match="exact",
    )
    browser.detections.create(prc_name=run.prc_name, prc_name_match="exact", exe="/other", exe_match="exact")
    assert client.get(url).json()["applications"][0]["id"] == ""

    browser.detections.create(prc_name=run.prc_name, prc_name_match="exact", exe="/opt/", exe_match="contains")
    other = Application.objects.create(name=browser.name)
    other.detections.create(exe=run.exe, exe_match="exact")
    draft = client.get(url).json()
    assert not draft["daily"]
    assert draft["mode"] == "observe"
    assert {item["id"] for item in draft["applications"]} == {f"{browser.pk}", f"{other.pk}"}
    interval = schedule_record.intervals.get()
    chosen = next(item for item in draft["applications"] if item["id"] == f"{other.pk}")
    payload = {
        "interval": f"{interval.pk}", "version": draft["version"], "minutes": "45",
        "detections": json.dumps(chosen["detections"]),
    }
    assert client.post(url, payload).status_code == 400
    assert client.post(url, {**payload, "application": chosen["id"]}).json() == {"ok": True}
    account.refresh_from_db()
    assert account.schedule == schedule_record
    assert account.mode == "restrict"
    assert interval.apps.get(application=browser).max_time == 3600
    assert interval.apps.get(application=other).max_time == 2700

@pytest.mark.parametrize(("day", "hours"), [("2026-03-08", 23), ("2026-11-01", 25)])
def test_dashboard_displays_local_hours_across_clock_changes(
    request_client: Callable[..., Client], user_create: Callable[..., User], computer_record: Computer,
    activity_run_create: Callable[..., None], day: str, hours: int, url_dashboard: str,
) -> None:
    zone = ZoneInfo("America/New_York")
    started = int(datetime.fromisoformat(day).replace(tzinfo=zone).timestamp())
    duration = hours * 3_600
    activity_run_create(computer_record.accounts.get(), started=started, finished=started + duration, duration=duration)
    client = request_client(user=user_create(attributes={"is_staff": True}))

    with timezone.override(zone):
        response = client.get(url_dashboard, {"day": day}, HTTP_ACCEPT_LANGUAGE="ru")

    content = response.content.decode()
    chart = read_chart(content, "activity-chart-data")

    assert "Активность" in content
    assert f"{hours} ч 0 мин" in content
    assert len(chart["labels"]) == hours
    assert len(set(chart["tooltipTitles"])) == hours
    assert chart["datasets"][0]["data"] == [3_600] * hours

@pytest.mark.parametrize(
    ("period", "days", "buckets"),
    [("7-days", 7, 7), ("30-days", 30, 30), (None, 1, 24)],
)
@pytest.mark.parametrize(
    ("request_options", "contains_filter"),
    [
        ({}, True),
        ({"HTTP_HX_REQUEST": "true", "HTTP_HX_TRIGGER": "activity-filter"}, True),
        ({"HTTP_HX_REQUEST": "true", "HTTP_HX_TRIGGER": "activity-usage"}, False),
    ],
    ids=["page", "filter", "refresh"],
)
def test_dashboard_applies_the_same_period_and_person_to_graph_and_applications(
    request_client: Callable[..., Client],
    user_create: Callable[..., User],
    computer_record: Computer,
    person_record: Person,
    activity_run_create: Callable[..., None],
    period: str | None,
    days: int,
    buckets: int,
    request_options: dict[str, str],
    contains_filter: bool, url_dashboard: str,
) -> None:
    account = computer_record.accounts.get()
    account.person = person_record
    account.save(update_fields=("person",))
    other_person = Person.objects.create(name="Synthetic other person")
    other = Account.objects.create(computer=computer_record, person=other_person, uid=1002, mode="observe")
    till = int(timezone.now().timestamp())
    since = till - (days - 1) * 86_400 - 12 * 3_600

    for kind in ("session", "prc"):
        activity_run_create(account, kind=kind, started=since, finished=since + 3_600, duration=600)
        activity_run_create(account, kind=kind, started=till - 3_600, finished=till, duration=900)

    activity_run_create(
        account, kind="prc", started=since - 3_601, finished=since - 1,
        duration=3_600, prc_name="synthetic-old-app",
    )
    activity_run_create(other, started=till - 3_600, finished=till, duration=3_600)
    activity_run_create(
        other, kind="prc", started=till - 3_600, finished=till,
        duration=3_600, prc_name="synthetic-other-app",
    )
    filters = {"person": person_record.pk}

    if period is not None:
        filters["period"] = period

    client = request_client(user=user_create(attributes={"is_staff": True}))

    response = client.get(url_dashboard, filters, **request_options)
    content = response.content.decode()
    people = read_chart(content, "activity-chart-data")

    assert response.status_code == 200
    assert ("id=\"activity-filter\"" in content) is contains_filter
    assert len(people["labels"]) == buckets
    assert len(people["tooltipTitles"]) == buckets
    assert [dataset["label"] for dataset in people["datasets"]] == [person_record.name]
    assert sum(people["datasets"][0]["data"]) == 1_500
    assert "title=\"25:00\"" in content
    assert "synthetic-old-app" not in content
    assert "synthetic-other-app" not in content

def test_open_runs_do_not_accrue_usage_during_lost_contact(
    request_client: Callable[..., Client], user_create: Callable[..., User], computer_record: Computer,
    calendar_time: TimeMachineFixture, activity_run_create: Callable[..., None], url_dashboard: str,
) -> None:
    started = int(timezone.now().timestamp()) - 3_600
    account = computer_record.accounts.get()

    for kind in ("session", "prc"):
        activity_run_create(account, kind=kind, started=started, finished=None, duration=600)

    client = request_client(user=user_create(attributes={"is_staff": True}))

    for offset in (3_600, 7_200):
        calendar_time.move_to(datetime.fromtimestamp(started + offset, UTC), tick=False)
        content = client.get(url_dashboard).content.decode()
        people = read_chart(content, "activity-chart-data")

        assert sum(sum(row["data"]) for row in people["datasets"]) == 600
        assert "title=\"10:00\"" in content
        assert "Last observed:" in content
        assert "Last received:" in content

@pytest.mark.parametrize(("browser", "calendar", "title"), [
    ("ru-RU", "ru", "Активность"),
    ("de-AT", "de", "Aktivität"),
    ("es-ES", "es", "Actividad"),
    ("zh-Hans", "zh", "活动"),
    ("hi-IN", "hi", "गतिविधि"),
])
def test_dashboard_uses_the_matching_calendar(
    request_client: Callable[..., Client], user_create: Callable[..., User], url_dashboard: str,
    browser: str, calendar: str, title: str,
) -> None:
    client = request_client(user=user_create(attributes={"is_staff": True}))
    response = client.get(url_dashboard, HTTP_ACCEPT_LANGUAGE=browser)
    content = response.content.decode()

    assert f"<h1>{title}</h1>" in content
    assert f"vendor/flatpickr/{calendar}.js" in content
    assert content.count("vendor/flatpickr/") == 3

@timezone.override("UTC")
def test_activity_details_show_observed_time_and_respect_filters(
    request_client: Callable[..., Client], user_create: Callable[..., User], computer_record: Computer,
    activity_run_create: Callable[..., None], url_dashboard: str, url_session_details: Callable[[int], str],
    url_application_details: Callable[[int, int], str],
) -> None:
    account = computer_record.accounts.get()
    client = request_client(user=user_create(attributes={"is_staff": True}))
    start = int(datetime(2026, 10, 6, 11, tzinfo=UTC).timestamp())
    activity_run_create(account, started=start, finished=start + 600, duration=600)
    activity_run_create(account, kind="prc", started=start, finished=None, duration=600)
    activity_run_create(account, kind="prc", started=start + 60, finished=start + 324, duration=264)
    login = account.activitysession_set.get()
    account.applicationrun_set.update(session_ident=login.ident)
    session_url = url_session_details(account.pk)
    run = account.applicationrun_set.latest("started")
    app_url = url_application_details(account.pk, run.pk)
    filters = {"period": "today"}

    card = client.get(url_dashboard).content.decode()
    sessions = client.get(session_url, filters).content.decode()
    launches = client.get(app_url, filters).content.decode()

    assert session_url in card and app_url in card
    assert "06.10 11:00:00 – 11:10:00" in sessions
    assert "Finished: User" in sessions
    assert "Last observed: 06.10 11:10:00" in launches
    assert "11:01:00 – 11:05:24" in launches
    assert "Overlapping runs" in launches and "<strong>10:00</strong>" in launches
    assert "11:01:00" not in client.get(app_url, {**filters, "day": "2026-10-05"}).content.decode()
    assert client.get(session_url, {"period": "invalid"}).status_code == 400
    assert client.get(url_application_details(account.pk, run.pk + 1), filters).status_code == 404
    account.mode = "disabled"
    account.save()
    assert client.get(session_url, filters).status_code == 404
