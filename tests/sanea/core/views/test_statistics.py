"""Activity tables, filters and reported timestamps."""

import json
from collections.abc import Callable
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest
from django.test import Client
from django.utils import timezone
from django.utils.formats import date_format
from sanelib.protocol import ActivityBatch
from time_machine import TimeMachineFixture

from sanea.core.models import Computer, User
from sanea.core.services.client_activity import store_activity_batch


def test_statistics_filters_and_renders_received_activity(
    request_client: Callable[..., Client],
    user_create: Callable[..., User],
    computer_record: Computer,
    client_activity: ActivityBatch,
    calendar_time: TimeMachineFixture, url_dashboard: str, url_account_limits: Callable[[int], str],
    url_quick_limit: Callable[[int, int], str],
) -> None:
    staff_user = user_create(attributes={"is_staff": True})
    account = computer_record.accounts.get()
    store_activity_batch(account, client_activity)
    other_account = computer_record.accounts.create(uid=1002, login="other", name="Other", mode="observe")
    calendar_time.move_to("2026-10-06T13:00:00+00:00", tick=False)
    store_activity_batch(other_account, client_activity)
    client = request_client(user=staff_user)
    filters = {"period": "7-days", "computer": computer_record.pk, "account": account.pk}

    with timezone.override("America/New_York"):
        response = client.get(url_dashboard, filters)
        ajax_response = client.get(
            url_dashboard, filters,
            HTTP_HX_REQUEST="true", HTTP_HX_TRIGGER="activity-filter",
        )

    content = response.content.decode()
    ajax_content = ajax_response.content.decode()
    zone = ZoneInfo("America/New_York")
    local_last_used = datetime.fromtimestamp(client_activity.records[1].segments[-1][1], zone)
    received = timezone.localtime(account.applicationrun_set.get().updated, zone)

    assert response.status_code == 200
    assert "Activity" in content
    assert "id=\"activity-filter\"" in content
    assert f"action=\"{url_dashboard}\"" in content
    assert f"hx-get=\"{url_dashboard}\"" in content
    assert "id=\"system-status\"" not in content
    assert "class=\"reports\"" in content
    assert url_quick_limit(account.pk, account.applicationrun_set.get().pk) in content
    assert url_account_limits(other_account.pk) not in content
    assert "sanea/js/activity-charts.js" in content
    assert "id=\"activity-chart\"" in content
    assert "50:17" in content
    assert "yandex_browser" in content
    assert "Launches" in content
    assert "Application usage" not in content
    assert "usage-breakdown" not in content
    assert "exclusions-dialog" not in content
    assert "workspace.js" not in content
    assert "Recent activity" not in content
    assert "3,137" not in content
    assert "Time totals include only completed sessions and application runs" not in content
    assert "Other accounts in this selection may have older data." not in content
    assert ajax_response.status_code == 200
    assert "id=\"activity-area\"" in ajax_content
    assert "yandex_browser" in ajax_content
    assert "masthead" not in ajax_content

    for rendered in (content, ajax_content):
        assert (
            f"Last received: {date_format(received, "SHORT_DATETIME_FORMAT")}"
            in rendered
        )
        assert "Last observed:" in rendered
        assert "America/New_York" in rendered
        assert "Asia/Novosibirsk" not in rendered
        assert "(UTC)" not in rendered
        assert "Last used" in rendered
        assert f"Last used: {date_format(local_last_used, "d.m H:i")}" in rendered

@pytest.mark.parametrize(
    "request_options",
    [{}, {"HTTP_HX_REQUEST": "true", "HTTP_HX_TRIGGER": "activity-filter"}],
    ids=["page", "fragment"],
)
@pytest.mark.parametrize(
    ("language", "explanation"),
    [
        ("en", "No duration yet"),
        ("ru", "Длительности пока нет"),
    ],
)
def test_statistics_shows_a_dash_until_application_usage_is_received(
    request_client: Callable[..., Client],
    user_create: Callable[..., User],
    computer_record: Computer,
    client_activity: ActivityBatch,
    request_options: dict[str, str],
    language: str,
    explanation: str, url_dashboard: str,
) -> None:
    account = computer_record.accounts.get()
    application = client_activity.records[1]
    pending = application.model_copy(update={"revision": 1, "finished": None, "actor": None, "segments": ()})
    store_activity_batch(account, ActivityBatch(records=(pending,)))
    client = request_client(user=user_create(attributes={"is_staff": True}))

    response = client.get(
        url_dashboard, {"period": "7-days"}, HTTP_ACCEPT_LANGUAGE=language, **request_options,
    )
    rendered = response.content.decode()

    assert response.status_code == 200
    assert "yandex_browser" in rendered
    assert f"title=\"{explanation}\">—</span>" in rendered
    assert "title=\"0:00\"" not in rendered

    store_activity_batch(account, client_activity)

    completed_response = client.get(
        url_dashboard, {"period": "7-days"}, HTTP_ACCEPT_LANGUAGE=language, **request_options,
    )
    completed = completed_response.content.decode()

    assert completed_response.status_code == 200
    assert "title=\"52:17\"" in completed
    assert ">—</span>" not in completed

def test_statistics_today_chart_uses_the_sanea_day_instead_of_the_computer_day(
    request_client: Callable[..., Client],
    user_create: Callable[..., User],
    computer_record: Computer,
    client_activity: ActivityBatch,
    calendar_time: TimeMachineFixture, url_dashboard: str,
) -> None:
    timestamp = int(datetime(2026, 10, 2, 2, tzinfo=UTC).timestamp())
    offset = timestamp - client_activity.records[0].started
    runs = tuple(
        run.model_copy(update={
            "started": run.started + offset, "finished": run.finished + offset, "observed_at": run.observed_at + offset,
            "segments": ((run.started + offset, run.finished + offset),),
        }) for run in client_activity.records[:2]
    )
    store_activity_batch(computer_record.accounts.get(), ActivityBatch(records=runs))
    calendar_time.move_to("2026-10-02T03:30:00+00:00", tick=False)
    client = request_client(user=user_create(attributes={"is_staff": True}))

    with timezone.override("America/New_York"):
        response = client.get(url_dashboard)

    rendered = response.content.decode()
    chart_data = rendered.split("<script id=\"activity-chart-data\" type=\"application/json\">", 1)[1]
    chart_content = chart_data.split("</script>", 1)[0]
    chart = json.loads(chart_content)

    assert response.status_code == 200
    assert computer_record.timezone == "Asia/Novosibirsk"
    assert chart["labels"] == [f"{hour:02d}:00" for hour in range(24)]
    assert chart["datasets"][0]["data"] == [0] * 22 + [3017, 0]
    assert "yandex_browser" in rendered

@pytest.mark.parametrize(
    ("filters", "expected"),
    [
        ({"period": "7-days"}, [0, 600, 600, 1_200, 0, 0, 0]),
        ({"period": "day", "day": "2026-10-02"}, [600] + [0] * 23),
    ],
)
def test_statistics_chart_uses_actual_days_and_leaves_sleep_empty(
    request_client: Callable[..., Client], user_create: Callable[..., User], computer_record: Computer,
    activity_run_create: Callable[..., None], filters: dict[str, str], expected: list[int], url_dashboard: str,
) -> None:
    zone = ZoneInfo("America/New_York")
    started = int(datetime(2026, 10, 1, 23, 50, tzinfo=zone).timestamp())
    finished = int(datetime(2026, 10, 3, 12, 20, tzinfo=zone).timestamp())
    activity_run_create(
        computer_record.accounts.get(), started=started, finished=finished, duration=2_400,
        intervals=[
            {"timestamp": int(datetime(2026, 10, 2, 0, 10, tzinfo=zone).timestamp()), "duration": 1_200},
            {"timestamp": finished, "duration": 1_200},
        ],
    )
    client = request_client(user=user_create(attributes={"is_staff": True}))

    with timezone.override(zone):
        response = client.get(url_dashboard, filters)

    content = response.content.decode()
    serialized = content.split("<script id=\"activity-chart-data\" type=\"application/json\">", 1)[1]
    chart = json.loads(serialized.split("</script>", 1)[0])

    assert response.status_code == 200
    assert chart["datasets"][0]["data"] == expected

def test_statistics_explains_missing_activity_collection(
    computer_record: Computer,
    request_client: Callable[..., Client],
    user_create: Callable[..., User], url_people: str, url_dashboard: str,
) -> None:
    computer_record.accounts.update(mode="disabled")
    staff_user = user_create(attributes={"is_staff": True})

    response = request_client(user=staff_user).get(url_dashboard)
    content = response.content.decode()

    assert response.status_code == 200
    assert "No accounts with activity collection enabled match this selection." in content
    assert f"href=\"{url_people}\"" in content
    assert "Screen time" not in content
    assert "No activity data has been received" not in content
    assert "Correct the filters to view activity." not in content
    assert "id=\"system-status\"" not in content

def test_statistics_distinguishes_missing_events_from_no_activity_in_the_period(
    request_client: Callable[..., Client],
    user_create: Callable[..., User],
    computer_record: Computer,
    client_activity: ActivityBatch, url_dashboard: str,
) -> None:
    staff_user = user_create(attributes={"is_staff": True})
    client = request_client(user=staff_user)
    account = computer_record.accounts.get()

    pending_response = client.get(url_dashboard)
    pending_content = pending_response.content.decode()

    assert "No activity data has been received for these accounts yet." in pending_content
    assert "Last received:" not in pending_content
    assert "Screen time" not in pending_content

    store_activity_batch(account, client_activity)

    received_response = client.get(url_dashboard)
    received_content = received_response.content.decode()

    assert "No activity data has been received" not in received_content
    assert "Last received:" in received_content
    assert "No screen time was recorded for this period." in received_content
    assert "No application use was recorded for this period." in received_content

@pytest.mark.parametrize(
    "request_options",
    [{}, {"HTTP_HX_REQUEST": "true", "HTTP_HX_TRIGGER": "activity-filter"}],
    ids=["page", "fragment"],
)
def test_statistics_rejects_invalid_filters(
    request_client: Callable[..., Client],
    user_create: Callable[..., User],
    request_options: dict[str, str], url_dashboard: str,
) -> None:
    staff_user = user_create(attributes={"is_staff": True})

    response = request_client(user=staff_user).get(
        url_dashboard, {"period": "invalid"}, **request_options,
    )
    content = response.content.decode()

    assert response.status_code == 200
    assert "Correct the filters to view activity." in content
    assert "id=\"activity-chart\"" not in content

@pytest.mark.parametrize("fragment", [False, True], ids=["page", "fragment"])
def test_statistics_calendar_filters_one_local_day_and_groups_applications_on_the_card(
    request_client: Callable[..., Client], user_create: Callable[..., User], computer_record: Computer,
    activity_run_create: Callable[..., None], fragment: bool, url_dashboard: str,
) -> None:
    account = computer_record.accounts.get()
    started = int(datetime(2026, 10, 2, 2, tzinfo=UTC).timestamp())
    activity_run_create(
        account, kind="prc", started=started, finished=started + 60, duration=60,
        application={"ident": "steam:game:440", "name": "Team Fortress 2"},
    )
    activity_run_create(
        account, kind="prc", started=started + 120, finished=started + 180, duration=60,
        application={"ident": "steam:game:440", "name": "Team Fortress 2"},
    )
    client = request_client(user=user_create(attributes={"is_staff": True}))
    request_options = {"HTTP_HX_REQUEST": "true", "HTTP_HX_TRIGGER": "activity-filter"} if fragment else {}

    with timezone.override("America/New_York"):
        response = client.get(
            url_dashboard, {"period": "day", "day": "2026-10-01"},
            **request_options,
        )

    content = response.content.decode()
    assert response.status_code == 200
    assert content.count("class=\"listitem usage\"") == 1
    assert "Team Fortress 2" in content
    assert "Launches: 2" in content
    assert "title=\"2:00\"" in content
    assert "value=\"2026-10-01\"" in content
    assert "period%3Dday%26day%3D2026-10-01" in content

    if not fragment:
        assert "vendor/flatpickr/flatpickr.min.js" in content
        assert "vendor/flatpickr/flatpickr.min.css" in content
        assert "vendor/flatpickr/ru.js" not in content
