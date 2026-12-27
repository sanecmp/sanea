"""Data-backed fixtures for browser view tests."""

import json
from collections.abc import Callable
from datetime import datetime
from typing import Any

import pytest
from django.http import HttpResponse
from django.test import Client
from django.urls import reverse
from time_machine import TimeMachineFixture

from sanea.core.client import VERIFIED_CERTIFICATE_FINGERPRINT_META
from sanea.core.models import Account, Application, Computer, Person, Schedule


@pytest.fixture(autouse=True)
def calendar_time(time_machine: TimeMachineFixture) -> TimeMachineFixture:
    """Keep reporting periods, contact statuses and command timestamps deterministic."""
    time_machine.move_to("2026-10-06T12:00:00+00:00", tick=False)
    return time_machine

@pytest.fixture
def people_payload(datafix_read: Callable[[str], str]) -> dict[str, Any]:
    """Load representative people form data."""
    return json.loads(datafix_read("people.json"))

@pytest.fixture
def read_account_draft() -> Callable[[HttpResponse], dict]:
    """Read the schedule JSON that the account editor actually receives."""

    def read(response: HttpResponse) -> dict:
        assert response.status_code == 200
        data = response.content.decode().split("id=\"schedule-data\" type=\"application/json\">", 1)[1]
        return json.loads(data.split("</script>", 1)[0])

    return read

@pytest.fixture
def person_record(people_payload: dict[str, Any]) -> Person:
    """Create one person shown by browser views."""
    return Person.objects.create(**people_payload["existing"])

@pytest.fixture
def computer_payload(datafix_read: Callable[[str], str]) -> dict[str, Any]:
    """Load a registered computer with one local account."""
    return json.loads(datafix_read("computers.json"))

@pytest.fixture
def computer_record(computer_payload: dict[str, Any]) -> Computer:
    """Create a computer and its reported local account."""
    computer_data = dict(computer_payload["computer"])
    computer_data["last_seen"] = datetime.fromisoformat(computer_data["last_seen"])
    computer = Computer.objects.create(**computer_data)
    Account.objects.create(computer=computer, **computer_payload["account"])
    return computer

@pytest.fixture
def schedule_record() -> Schedule:
    """Create one editable schedule with a catalogue application."""
    schedule = Schedule.objects.create(name="School days")
    interval = schedule.intervals.create(
        weekdays=16, since=900, till=1200, max_sessions=3, max_duration=7200, break_duration=7200,
    )
    browser = Application.objects.create(name="Browser")
    browser.detections.create(prc_name="browser", prc_name_match="exact")
    interval.apps.create(application=browser, max_time=3600)
    return schedule

@pytest.fixture
def client_registration_payload(datafix_read: Callable[[str], str]) -> dict[str, Any]:
    """Load representative sanex registration metadata."""
    return json.loads(datafix_read("client_registration.json"))

@pytest.fixture
def client_registration_confirm_payload(datafix_read: Callable[[str], str]) -> dict[str, Any]:
    """Load representative authenticated registration data."""
    return json.loads(datafix_read("client_registration_confirm.json"))

@pytest.fixture
def client_sync_payload(datafix_read: Callable[[str], str], computer_record: Computer) -> dict[str, Any]:
    """Report the configuration received during registration."""
    payload = json.loads(datafix_read("client_sync.json"))
    payload["request"]["config_ident"] = computer_record.materialize_config().ident
    return payload

@pytest.fixture
def updates_payload(datafix_read: Callable[[str], str]) -> dict[str, Any]:
    """Load valid and invalid global sanex update form values."""
    return json.loads(datafix_read("updates.json"))

@pytest.fixture
def url_client_activity() -> str:
    """Resolve the enrolled test account's HTTPS API."""
    return reverse("core:client_activity", kwargs={"uid": 1001})

@pytest.fixture
def url_sign_in() -> str:
    return reverse("core:sign_in")

@pytest.fixture
def url_sign_out() -> str:
    return reverse("core:sign_out")

@pytest.fixture
def url_people() -> str:
    return reverse("core:people")

@pytest.fixture
def url_computers() -> str:
    return reverse("core:computers")

@pytest.fixture
def url_computer_commands() -> str:
    return reverse("core:computer_commands")

@pytest.fixture
def url_dashboard() -> str:
    return reverse("core:dashboard")

@pytest.fixture
def url_admin_index() -> str:
    return reverse("admin:index")

@pytest.fixture
def url_client_sync() -> str:
    return reverse("core:client_sync")

@pytest.fixture
def url_client_register() -> str:
    return reverse("core:client_register")

@pytest.fixture
def url_client_register_confirm() -> str:
    return reverse("core:client_register_confirm")

@pytest.fixture
def url_client_log() -> str:
    return reverse("core:client_log")

@pytest.fixture
def url_account_limits() -> Callable[[int], str]:
    return lambda account_id: reverse("core:account_limits", args=(account_id,))

@pytest.fixture
def url_quick_limit() -> Callable[[int, int], str]:
    return lambda account_id, run_id: reverse("core:quick_limit", args=(account_id, run_id))

@pytest.fixture
def url_edit_schedule() -> Callable[[int], str]:
    return lambda schedule_id: reverse("core:edit_schedule", args=(schedule_id,))

@pytest.fixture
def post_sync(url_client_sync: str) -> Callable[..., HttpResponse]:
    def send(client: Client, computer: Computer, payload: dict[str, Any], **extra: object) -> HttpResponse:
        request_extra = {
            VERIFIED_CERTIFICATE_FINGERPRINT_META: computer.certificate_fingerprint,
            "REMOTE_ADDR": "192.168.1.77",
            **extra,
        }
        return client.post(
            url_client_sync,
            json.dumps(payload),
            content_type="application/json",
            **request_extra,
        )

    return send

@pytest.fixture
def url_session_details() -> Callable[[int], str]:
    return lambda account_id: reverse("core:session_details", args=(account_id,))

@pytest.fixture
def url_application_details() -> Callable[[int, int], str]:
    return lambda account_id, run_id: reverse("core:application_details", args=(account_id, run_id))
