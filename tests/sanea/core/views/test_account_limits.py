"""Tests for the account schedule editor and its atomic publication."""

import json
from collections.abc import Callable
from urllib.parse import urlsplit

import pytest
from django.http import HttpResponse
from django.test import Client
from django.urls import reverse
from sanelib.protocol import ActivityBatch

from sanea.core.forms.account_limits import AccountLimitsForm
from sanea.core.models import (
    Account,
    Application,
    ApplicationRun,
    AppLimit,
    Computer,
    ComputerConfig,
    DetectionRule,
    Interval,
    Person,
    Schedule,
    User,
)
from sanea.core.services.client_activity import store_activity_batch


@pytest.fixture
def limits_card_account(computer_record: Computer, person_record: Person, schedule_record: Schedule) -> Account:
    account = computer_record.accounts.get()
    account.person = person_record
    account.schedule = schedule_record
    account.save(update_fields=("person", "schedule", "updated"))
    return account

@pytest.fixture
def editor(request_client: Callable[..., Client], user_create: Callable[..., User]) -> Client:
    return request_client(user=user_create(attributes={"is_staff": True}))

def build_card_post(account: Account, *, mode: str = "restrict") -> dict:
    """Use complete values and preserve second precision across the editor's minute inputs."""
    draft = AccountLimitsForm(account=account).draft
    data = {"mode": mode, "version": draft["version"]}

    if mode == "restrict":
        data["intervals"] = json.dumps(draft["intervals"])

    return data

def read_limits_state() -> dict[str, object]:
    """Include configurations and the global catalogue in atomicity checks."""
    models = (Account, Schedule, Interval, Application, DetectionRule, AppLimit, Computer, ComputerConfig)
    return {model.__name__: tuple(model.objects.order_by("pk").values()) for model in models}

@pytest.mark.parametrize("method", ["get", "post"])
def test_account_limits_requires_management_user(
    request_client: Callable[..., Client],
    user_create: Callable[..., User],
    computer_record: Computer,
    method: str, url_sign_in: str, url_account_limits: Callable[[int], str],
) -> None:
    url = url_account_limits(computer_record.accounts.get().pk)
    regular_user = user_create()

    anonymous_response = getattr(request_client(), method)(url)
    regular_response = getattr(request_client(user=regular_user), method)(url)

    assert anonymous_response.status_code == 302
    assert anonymous_response.url.startswith(url_sign_in)
    assert regular_response.status_code == 403

def test_get_preserves_schedule_and_scopes_suggestions(
    request_client: Callable[..., Client],
    user_create: Callable[..., User],
    limits_card_account: Account,
    client_activity: ActivityBatch,
    read_account_draft: Callable[[HttpResponse], dict], url_account_limits: Callable[[int], str],
) -> None:
    account = limits_card_account
    sibling = Account.objects.create(
        computer=account.computer, person=account.person, schedule=account.schedule,
        uid=1002, login="sibling", name="Sibling account", mode="restrict",
    )
    source = account.computer.accounts.create(
        uid=1003, login="separate", schedule=Schedule.objects.create(name="Separate"), mode="restrict",
    )
    source.schedule.intervals.create(weekdays=1, since=480, till=720)
    store_activity_batch(account, client_activity)
    ApplicationRun.objects.filter(account=account).update(
        app_id="desktop:org.example.Browser", app_name="Synthetic browser",
    )
    store_activity_batch(sibling, client_activity)
    ApplicationRun.objects.filter(account=sibling).update(
        prc_name="sibling_application", app_id="desktop:org.example.Sibling", app_name="Sibling app",
    )
    staff_user = user_create(attributes={"is_staff": True})
    before = read_limits_state()

    client = request_client(user=staff_user)
    url = url_account_limits(account.pk)
    response = client.get(url)
    content = response.content.decode()

    assert response.status_code == 200
    assert "id=\"schedule-card\"" in content
    copy_dialog = content.split("<dialog id=\"copy-settings\"", 1)[1].split("</dialog>", 1)[0]
    assert reverse("core:edit_schedule", args=(sibling.schedule_id,), query={"draft": 1}) not in copy_dialog
    assert reverse("core:edit_schedule", args=(source.schedule_id,), query={"draft": 1}) in copy_dialog
    assert ">Copy settings</button>" in copy_dialog
    assert "Preview" not in copy_dialog
    assert "id=\"exclusions-dialog\"" in content
    assert "data-open=\"exclusions-dialog\"" in content
    assert "full-limits" not in content
    assert "advanced=1" not in content
    assert "yandex_browser" in content
    assert "sibling_application" not in content
    assert "desktop:org.example.Browser" in content
    assert "Synthetic browser" in content
    assert "desktop:org.example.Sibling" not in content
    data = read_account_draft(response)
    assert data == AccountLimitsForm(account=account).draft
    assert data["version"]
    assert data["shared"]
    interval, = data["intervals"]
    assert interval["id"] == f"{account.schedule.intervals.get().pk}"
    assert interval["apps"][0]["id"] == f"{Application.objects.get().pk}"
    assert read_limits_state() == before

def test_empty_schedule_shows_no_confirmation_until_unsafe_save(
    request_client: Callable[..., Client],
    user_create: Callable[..., User],
    computer_record: Computer, url_account_limits: Callable[[int], str],
) -> None:
    account = computer_record.accounts.get()
    before = read_limits_state()
    client = request_client(user=user_create(attributes={"is_staff": True}))

    response = client.get(url_account_limits(account.pk))
    content = response.content.decode()

    assert response.status_code == 200
    assert "id=\"schedule-card\"" in content
    assert "\"intervals\": []" in content
    assert read_limits_state() == before

@pytest.mark.parametrize(("mode", "duration"), [("disabled", 7200), ("observe", 59), ("restrict", 1)])
def test_mode_change_preserves_shared_schedule(
    editor: Client, limits_card_account: Account, mode: str, duration: int, url_account_limits: Callable[[int], str],
) -> None:
    account = limits_card_account
    source = account.schedule
    source.intervals.update(max_duration=duration)
    account.computer.accounts.create(schedule=source, uid=1002, login="sibling")
    previous = source.build_client_config()
    url = url_account_limits(account.pk)

    response = editor.post(url, build_card_post(account, mode=mode))
    account.refresh_from_db()

    assert response.status_code == 302
    assert urlsplit(response.url).path == url
    assert account.mode == mode
    assert account.schedule == source
    assert Schedule.objects.count() == 1
    assert source.build_client_config() == previous

def test_explicit_copy_preserves_other_account_and_catalogue(
    editor: Client, limits_card_account: Account, url_account_limits: Callable[[int], str],
) -> None:
    account = limits_card_account
    source = account.schedule
    previous = source.build_client_config()
    other = Computer.objects.create(hostname="other-pc", status="allowed", timezone="Asia/Novosibirsk")
    sibling = other.accounts.create(schedule=source, uid=1001, login="other", name="Other", mode="restrict")
    other_config = other.materialize_config()
    previous_config = account.computer.materialize_config()
    data = build_card_post(account)
    row, = json.loads(data["intervals"])
    row.update(max_duration="60", break_duration="15", since="14:00", till="19:00")
    row["apps"][0]["max_time"] = "30"
    data["intervals"] = json.dumps([row])
    url = url_account_limits(account.pk)
    before = read_limits_state()

    assert editor.post(url, data).status_code == 409
    assert read_limits_state() == before
    response = editor.post(url, {**data, "scope": "copy"})
    account.refresh_from_db()
    sibling.refresh_from_db()
    other.refresh_from_db()

    assert response.status_code == 302
    assert account.mode == "restrict"
    assert account.schedule != source
    assert sibling.schedule == source
    assert source.build_client_config() == previous
    interval = account.schedule.intervals.get()
    assert interval.pk != source.intervals.get().pk
    assert interval.apps.get().application_id == Application.objects.get().pk
    assert (interval.max_duration, interval.break_duration, interval.apps.get().max_time) == (3600, 900, 1800)
    assert (interval.since, interval.till) == (840, 1140)
    assert other.current_config_id == other_config.pk
    assert account.computer.current_config_id != previous_config.pk

def test_create_schedule_and_application_in_one_save(
    editor: Client, computer_record: Computer, url_account_limits: Callable[[int], str],
) -> None:
    account = computer_record.accounts.get()
    data = build_card_post(account)
    data["intervals"] = json.dumps([{
        "id": "", "weekdays": 32, "since": "15:00", "till": "18:00",
        "max_sessions": "2", "max_duration": "60", "break_duration": "15",
        "apps": [{
            "id": "", "name": "Browser", "max_time": "30",
            "detections": [{"prc_name": "browser", "prc_name_match": "exact"}],
        }],
    }])

    response = editor.post(url_account_limits(account.pk), data)
    account.refresh_from_db()
    computer_record.refresh_from_db()

    assert response.status_code == 302
    assert account.mode == "restrict"
    interval = account.schedule.intervals.get()
    assert (interval.max_duration, interval.break_duration, interval.max_sessions) == (3600, 900, 2)
    assert (interval.since, interval.till, interval.weekdays) == (900, 1080, 32)
    assert interval.apps.get().max_time == 1800
    assert computer_record.current_config.decode().applications[0].detections[0].prc_name == "browser"

def test_reuse_catalogue_rules_on_another_computer_without_overwriting_newer_edits(
    editor: Client, computer_record: Computer, schedule_record: Schedule, url_account_limits: Callable[[int], str],
) -> None:
    browser = schedule_record.intervals.get().apps.get().application
    browser.detections.create(app_id="desktop:browser")
    other = Computer.objects.create(hostname="other", status="allowed")
    other.accounts.create(uid=1001, login="home", mode="restrict", schedule=schedule_record)
    account = computer_record.accounts.get()
    url = url_account_limits(account.pk)
    data = build_card_post(account)
    row = {
        "id": "", "weekdays": 127, "since": "00:00", "till": "24:00",
        "max_sessions": "", "max_duration": "", "break_duration": "0",
    }

    def choose_browser() -> dict:
        content = editor.get(url).content.decode()
        catalogue = json.loads(
            content.split("id=\"app-catalogue\" type=\"application/json\">")[1].split("</script>")[0],
        )
        entry, = catalogue["entries"]
        row["apps"] = [{**entry, "max_time": "15"}]
        return {**data, "catalogue_version": catalogue["version"], "intervals": json.dumps([row])}

    pending = choose_browser()
    browser.detections.create(app_id="flatpak:org.example.Browser")
    original = other.materialize_config().decode()
    before = read_limits_state()

    assert editor.post(url, pending).status_code == 409
    assert read_limits_state() == before
    assert editor.post(url, choose_browser()).status_code == 302
    computer_record.refresh_from_db()
    config = computer_record.current_config.decode()
    assert config.applications == original.applications
    assert len(config.applications[0].detections) == 3
    assert config.schedules[0].intervals[0].apps[0].max_time == 900
    assert Application.objects.count() == 1

def test_monitoring_does_not_create_an_empty_schedule(
    editor: Client, computer_record: Computer, url_account_limits: Callable[[int], str],
) -> None:
    account = computer_record.accounts.get()
    account.mode = "disabled"
    account.save()

    response = editor.post(url_account_limits(account.pk), build_card_post(account, mode="observe"))
    account.refresh_from_db()

    assert response.status_code == 302
    assert account.mode == "observe"
    assert account.schedule_id is None
    assert not Schedule.objects.exists()

@pytest.mark.parametrize(
    "updates",
    [
        pytest.param({"max_duration": "-0.001"}, id="negative-fractional-duration"),
        pytest.param({"break_duration": "bad"}, id="malformed-duration"),
        pytest.param({"max_duration": "1e1000000"}, id="excessive-duration-exponent"),
        pytest.param({"max_duration": "NaN"}, id="not-a-number-duration"),
        pytest.param({"since": "21:00"}, id="reversed-range"),
        pytest.param({"weekdays": True}, id="boolean-mask"),
        pytest.param({"apps": [{"name": "Other"}]}, id="incomplete-recognition"),
    ],
)
def test_invalid_row_preserves_every_setting_and_configuration(
    editor: Client, limits_card_account: Account, updates: dict, url_account_limits: Callable[[int], str],
) -> None:
    account = limits_card_account
    data = build_card_post(account)
    row, = json.loads(data["intervals"])
    row.update(updates)
    data["intervals"] = json.dumps([row])
    before = read_limits_state()

    response = editor.post(url_account_limits(account.pk), data)

    assert response.status_code == 400
    assert read_limits_state() == before

@pytest.mark.parametrize(
    ("updates", "status"),
    [
        pytest.param({"intervals": ""}, 400, id="missing-draft"),
        pytest.param({"intervals": "[]"}, 400, id="empty-restrictions"),
        pytest.param({"intervals": "["}, 400, id="malformed-draft"),
        pytest.param({"version": "old"}, 409, id="stale-version"),
        pytest.param({"version": ""}, 400, id="missing-version"),
        pytest.param({"mode": "bad"}, 400, id="unknown-mode"),
    ],
)
def test_reject_incomplete_or_stale_draft(
    editor: Client, limits_card_account: Account, updates: dict, status: int,
    url_account_limits: Callable[[int], str],
) -> None:
    account = limits_card_account
    data = build_card_post(account)
    before = read_limits_state()

    response = editor.post(url_account_limits(account.pk), {**data, **updates})

    assert response.status_code == status
    assert read_limits_state() == before

def test_reject_foreign_interval_or_mismatched_application(
    editor: Client, limits_card_account: Account, url_account_limits: Callable[[int], str],
) -> None:
    account = limits_card_account
    foreign = Schedule.objects.create(name="Other").intervals.create(weekdays=2, since=600, till=660)
    application = Application.objects.create(name="Other")
    application.detections.create(app_id="desktop:other")
    url = url_account_limits(account.pk)
    data = build_card_post(account)
    row, = json.loads(data["intervals"])
    before = read_limits_state()

    data["intervals"] = json.dumps([{**row, "id": f"{foreign.pk}"}])
    assert editor.post(url, data).status_code == 400
    row["apps"][0]["id"] = f"{application.pk}"
    data["intervals"] = json.dumps([row])
    assert editor.post(url, data).status_code == 400
    assert read_limits_state() == before

@pytest.mark.parametrize(("second_since", "valid"), [("18:00", False), ("19:00", True)], ids=["overlap", "touching"])
def test_validate_final_intervals_before_publication(
    editor: Client, limits_card_account: Account, second_since: str, valid: bool,
    url_account_limits: Callable[[int], str],
) -> None:
    account = limits_card_account
    previous = account.schedule.intervals.get()
    first_app = previous.apps.get()
    account.schedule.intervals.create(weekdays=16, since=1200, till=1320)
    data = build_card_post(account)
    rows = json.loads(data["intervals"])
    rows[0].update(since="16:00", till="19:00")
    rows[1].update(since=second_since, till="23:00")
    data["intervals"] = json.dumps(rows)
    before = read_limits_state()

    response = editor.post(url_account_limits(account.pk), data)

    assert response.status_code == (302 if valid else 400)

    if valid:
        assert list(account.schedule.intervals.values_list("since", "till")) == [(960, 1140), (1140, 1380)]
        assert previous.apps.get() == first_app

    else:
        assert read_limits_state() == before

@pytest.fixture
def url_new_schedule() -> str:
    return reverse("core:new_schedule")

@pytest.fixture
def url_schedule(
    schedule_record: Schedule, url_edit_schedule: Callable[[int], str],
) -> str:
    return url_edit_schedule(schedule_record.pk)

def test_schedule_requires_management_access(
    request_client: Callable[..., Client], user_create: Callable[..., User], url_new_schedule: str, url_schedule: str,
) -> None:
    regular = request_client(user=user_create())

    for url in (url_new_schedule, url_schedule):
        assert request_client().get(url).status_code == 302
        assert regular.get(url, {"draft": 1}).status_code == 403
        assert regular.post(url).status_code == 403

def test_create_without_accounts_then_attach_from_account_card(
    editor: Client, url_new_schedule: str,
    read_account_draft: Callable[[HttpResponse], dict], url_account_limits: Callable[[int], str],
    url_edit_schedule: Callable[[int], str],
) -> None:
    people = reverse("core:people", query={"schedules": 1})
    assert url_new_schedule in editor.get(people).content.decode()
    assert "name=\"name\"" in editor.get(url_new_schedule).content.decode()
    payload = {
        "version": editor.get(url_new_schedule, {"draft": 1}).json()["version"], "name": " Holidays ", "targets": "[]",
        "intervals": json.dumps([{
            "id": "", "weekdays": 127, "since": "09:00", "till": "21:00", "break_duration": "0",
            "max_sessions": "", "max_duration": "", "apps": [],
        }]),
    }

    assert editor.post(url_new_schedule, payload).json()["url"] == people
    assert editor.post(url_new_schedule, {**payload, "name": "holidays"}).status_code == 400
    schedule = Schedule.objects.get()
    assert schedule.name == "Holidays"
    assert not schedule.accounts.exists()
    assert not ComputerConfig.objects.exists()
    url = url_edit_schedule(schedule.pk)
    fragment = editor.get(people, HTTP_HX_REQUEST="true", HTTP_HX_TRIGGER="schedules-open").content.decode()
    assert url in fragment
    assert "Not assigned to anyone" in fragment

    computer = Computer.objects.create(hostname="home", status="allowed")
    account = computer.accounts.create(uid=1001, login="home")
    account_url = url_account_limits(account.pk)
    card = editor.get(account_url)
    assert f"{url}?draft=1" in card.content.decode()
    source = editor.get(url, {"draft": 1}).json()
    response = editor.post(account_url, {
        "version": read_account_draft(card)["version"], "mode": "restrict",
        "source": schedule.pk, "source_version": source["version"], "scope": "all",
        "intervals": json.dumps(source["intervals"]),
    })

    account.refresh_from_db()
    assert response.status_code == 302
    assert account.mode == "restrict"
    assert account.schedule == schedule
    assert Schedule.objects.count() == 1

def test_batch_assign_edit_and_remove_limits(
    editor: Client, url_schedule: str, schedule_record: Schedule, computer_record: Computer,
) -> None:
    first = computer_record.accounts.get()
    remote = Computer.objects.create(hostname="other", status="allowed", timezone="UTC")
    second = remote.accounts.create(uid=first.uid, login="other")
    suspended = remote.accounts.create(uid=first.uid + 1, login="paused", schedule=schedule_record, mode="disabled")
    draft = editor.get(url_schedule, {"draft": 1}).json()
    targets = json.dumps([f"{first.pk}", f"{second.pk}"])
    payload = {
        "version": draft["version"], "intervals": json.dumps(draft["intervals"]), "name": "School", "targets": targets,
    }

    assert editor.post(url_schedule, payload).status_code == 200
    assert editor.post(url_schedule, payload).status_code == 409
    assert schedule_record.accounts.filter(mode="restrict").count() == 2
    assert editor.get(url_schedule).content.decode().count("checked>") == 2
    draft = editor.get(url_schedule, {"draft": 1}).json()
    interval, = draft["intervals"]
    interval["apps"][0]["max_time"] = "15"
    payload.update(version=draft["version"], intervals=json.dumps([interval]))
    assert editor.post(url_schedule, payload).status_code == 200

    for computer in (computer_record, remote):
        computer.refresh_from_db()
        schedule, = computer.current_config.decode().schedules
        assert schedule.ident == schedule_record.pk
        assert schedule.intervals[0].ident == int(interval["id"])
        assert schedule.intervals[0].apps[0].max_time == 900

    payload.update(version=editor.get(url_schedule, {"draft": 1}).json()["version"], targets="[]")
    assert editor.post(url_schedule, payload).status_code == 200

    for account in (first, second):
        account.refresh_from_db()
        assert account.mode == "observe"
        assert account.schedule is None
        assert not account.computer.current_config.decode().schedules

    suspended.refresh_from_db()
    assert suspended.mode == "disabled"
    assert suspended.schedule == schedule_record

def test_assignment_rejects_partial_or_stale_selection(
    editor: Client, url_schedule: str, limits_card_account: Account,
) -> None:
    draft = editor.get(url_schedule, {"draft": 1}).json()
    payload = {"version": draft["version"], "intervals": json.dumps(draft["intervals"]), "name": "Revised"}
    before = read_limits_state()

    assert editor.post(url_schedule, payload).status_code == 400
    assert editor.post(url_schedule, {**payload, "targets": "[\"999999\"]"}).status_code == 400
    assert read_limits_state() == before

    limits_card_account.mode = "restrict"
    limits_card_account.save()
    before = read_limits_state()

    assert editor.post(url_schedule, {**payload, "targets": "[]"}).status_code == 409
    assert read_limits_state() == before

def test_single_assignment_identifies_the_schedule_and_replacement(
    editor: Client, limits_card_account: Account, url_people: str, url_computers: str,
    url_account_limits: Callable[[int], str], url_edit_schedule: Callable[[int], str],
) -> None:
    account = limits_card_account
    name = account.schedule.name
    pages = (url_people, url_computers)

    for url in pages:
        assert name not in editor.get(url).content.decode()

    account.mode = "restrict"
    account.save(update_fields=("mode", "updated"))

    for url in pages:
        assert f"Limits on schedule “{name}”" in editor.get(url).content.decode()

    card = editor.get(url_account_limits(account.pk)).content.decode()
    assert f"Schedule “{name}”" in card
    other = Schedule.objects.create(name="Holidays")
    assignment = editor.get(url_edit_schedule(other.pk)).content.decode()
    assert f"data-previous=\"{name}\"" in assignment
    current = editor.get(url_edit_schedule(account.schedule_id)).content.decode()
    assert "data-previous=" not in current

def test_assignment_rolls_back_changes_on_publication_failure(
    editor: Client, url_schedule: str, computer_record: Computer,
) -> None:
    first = computer_record.accounts.get()
    computer_record.materialize_config()
    remote = Computer.objects.create(hostname="west", status="allowed")
    second = remote.accounts.create(uid=first.uid, login="second")
    config = remote.materialize_config()
    ComputerConfig.objects.filter(pk=config.pk).update(payload=b"unreadable")
    draft = editor.get(url_schedule, {"draft": 1}).json()
    draft["intervals"][0]["apps"][0]["max_time"] = "25"
    before = read_limits_state()

    response = editor.post(url_schedule, {
        "version": draft["version"], "name": "Changed", "intervals": json.dumps(draft["intervals"]),
        "targets": json.dumps([f"{first.pk}", f"{second.pk}"]),
    })

    assert response.status_code == 400
    assert read_limits_state() == before
