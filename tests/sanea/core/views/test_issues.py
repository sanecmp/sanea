"""Tests for reported client issues."""

from collections.abc import Callable
from datetime import datetime
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from django.test import Client
from django.utils import timezone
from django.utils.formats import date_format
from sanelib.protocol import ActivityBatch, RecoveryNotice

from sanea.core.models import Application, Computer, User
from sanea.core.services.client_activity import store_activity_batch


@pytest.mark.parametrize("ajax", [False, True])
def test_issues_require_management_user(
    request_client: Callable[..., Client], user_create: Callable[..., User], ajax: bool, url_sign_in: str,
    url_computers: str,
) -> None:
    headers = {"HTTP_HX_REQUEST": "true", "HTTP_HX_TRIGGER": "computer-log-1"} if ajax else {}
    anonymous_response = request_client().get(url_computers, **headers)
    regular_response = request_client(user=user_create()).get(url_computers, **headers)

    assert anonymous_response.status_code == 302
    assert anonymous_response.url.startswith(url_sign_in)
    assert regular_response.status_code == 403

def test_issues_show_enforcement_failures_and_escaped_log_tail(
    request_client: Callable[..., Client],
    user_create: Callable[..., User],
    computer_record: Computer,
    client_activity: ActivityBatch, url_computers: str,
) -> None:
    staff_user = user_create(attributes={"is_staff": True})
    account = computer_record.accounts.get()
    store_activity_batch(account, client_activity)
    Application.objects.create(pk=client_activity.records[-1].application_ident, name="Browser")
    computer_record.replace_log_tail("failed <script>alert(1)</script>", None)
    client = request_client(user=staff_user)

    other = Computer.objects.create(hostname="another", log_tail="unrelated log")
    query = {"issues-period": "30-days", "log": computer_record.pk}
    headers = {"HTTP_HX_REQUEST": "true", "HTTP_HX_TRIGGER": f"computer-log-{computer_record.pk}"}
    url = url_computers

    with timezone.override("America/New_York"):
        overview = client.get(url).content.decode()
        content = client.get(url, query, **headers).content.decode()
        separate = client.get(url, {"log": other.pk}, **headers).content.decode()

    assert "data-log-output" not in overview
    assert "failed &lt;script&gt;alert(1)&lt;/script&gt;" in content
    assert "failed <script>" not in content
    assert "data-log-search" in content
    assert "data-copy-lines" in content
    assert "UID 1001" in content
    assert content.count("<b>Browser</b>") == 1
    assert "This window does not support automatic closing." in content
    assert "unrelated log" not in content
    assert "unrelated log" in separate
    assert "This window does not support automatic closing." not in separate

    local_timestamp = datetime.fromtimestamp(client_activity.records[-1].timestamp, ZoneInfo("America/New_York"))
    assert date_format(local_timestamp, "Y-m-d H:i") in content
    computer_record.replace_log_tail("refreshed", None)
    query.update({"issues-period": "day", "issues-day": "2025-01-01"})
    filtered = client.get(url, query, HTTP_HX_REQUEST="true", HTTP_HX_TRIGGER="issue-filter").content.decode()
    assert "No issues were reported for this period." in filtered
    assert "data-log-output" not in filtered
    assert "This window does not support automatic closing." not in filtered
    assert "refreshed" in client.get(url, query, **headers).content.decode()

def test_recovery_reports_last_known_observation_and_loss_of_usage(
    request_client: Callable[..., Client], user_create: Callable[..., User], computer_record: Computer,
    url_computers: str,
) -> None:
    moment = int(timezone.now().timestamp())
    issue = RecoveryNotice(ident=uuid4(), reason="restored", timestamp=moment, last_observed_at=moment - 600)
    damage = RecoveryNotice(ident=uuid4(), reason="corrupt", timestamp=moment)
    store_activity_batch(computer_record.accounts.get(), ActivityBatch(records=(issue, damage)))
    client = request_client(user=user_create(attributes={"is_staff": True}))
    response = client.get(url_computers, {"log": computer_record.pk})
    content = response.content.decode()

    assert content.count("UID 1001") == 1
    assert "<details class=\"my-4\"" not in content
    assert "Restored from backup. Some usage and quota data may be missing." in content
    assert "The computer isolated a damaged activity record." in content
    assert "Last observed" in content
    observed = datetime.fromtimestamp(moment - 600, timezone.get_current_timezone())
    assert date_format(observed, "SHORT_DATETIME_FORMAT") in content
