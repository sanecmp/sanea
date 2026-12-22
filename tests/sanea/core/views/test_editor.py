"""Profile dialogs and the shared schedule editor."""

import json
from collections.abc import Callable

import pytest
from django.http import HttpResponse
from django.test import Client
from sanelib.protocol import RunSnapshot

from sanea.core.models import Application, ApplicationRun, Computer, ComputerConfig, Person, Schedule, User


@pytest.mark.parametrize("ajax", [False, True], ids=["ordinary", "ajax"])
def test_profile_editor_keeps_form_actions_and_dialog_controls(
    request_client: Callable[..., Client], user_create: Callable[..., User], person_record: Person, ajax: bool,
    url_people: str,
) -> None:
    url = url_people
    client = request_client(user=user_create(attributes={"is_staff": True}))
    headers = {"HTTP_HX_REQUEST": "true", "HTTP_HX_TRIGGER": f"person-edit-{person_record.pk}"} if ajax else {}

    response = client.get(url, {"person": person_record.pk}, **headers)
    content = response.content.decode()

    assert response.status_code == 200
    assert "id=\"person-dialog-title\"" in content
    assert f"id=\"person-save\" data-dialog-panel method=\"post\" action=\"{url}\"" in content
    assert f"hx-post=\"{url}\" hx-target=\"#person-editor\" hx-swap=\"innerHTML\"" in content
    assert "hx-disabled-elt=\"find button[type='submit']\"" in content
    assert f"<input type=\"hidden\" name=\"person\" value=\"{person_record.pk}\">" in content
    assert "name=\"csrfmiddlewaretoken\"" in content
    assert f"id=\"person-cancel\" href=\"{url}\" data-dialog-close" in content
    assert "type=\"submit\" name=\"__submit\" value=\"person\"" in content

def test_attach_then_edit_shared_schedule_across_timezones(
    request_client: Callable[..., Client], user_create: Callable[..., User], computer_record: Computer,
    schedule_record: Schedule,
    read_account_draft: Callable[[HttpResponse], dict], url_account_limits: Callable[[int], str],
    url_edit_schedule: Callable[[int], str],
) -> None:
    client = request_client(user=user_create(attributes={"is_staff": True}))
    account = computer_record.accounts.get()
    remote = Computer.objects.create(hostname="west", status="allowed", timezone="UTC")
    owner = remote.accounts.create(uid=account.uid, login="alex", schedule=schedule_record, mode="restrict")
    previous = remote.materialize_config()
    url = url_account_limits(account.pk)
    source_url = url_edit_schedule(schedule_record.pk)
    target = read_account_draft(client.get(url))
    source = client.get(source_url, {"draft": 1}).json()
    payload = {
        "mode": "restrict", "version": target["version"], "source": schedule_record.pk, "scope": "all",
        "source_version": source["version"], "intervals": json.dumps(source["intervals"]),
    }

    assert client.post(url, {**payload, "source_version": "outdated"}).status_code == 409
    account.refresh_from_db()
    assert account.schedule_id is None
    assert account.mode == "observe"
    assert client.post(url, payload).status_code == 302
    account.refresh_from_db()
    remote.refresh_from_db()
    assert account.schedule_id == owner.schedule_id
    assert remote.current_config_id == previous.pk
    assert Schedule.objects.count() == 1
    draft = read_account_draft(client.get(url))
    assert draft["shared"]
    assert len(draft["recipients"]) == 2
    assert set(draft["zones"]) == {computer_record.timezone, remote.timezone}
    interval, = draft["intervals"]
    interval.update(till="24:00", weekdays=127)
    interval["apps"][0].update(max_time="", max_launches="0")
    change = {"mode": "restrict", "version": draft["version"], "scope": "all", "intervals": json.dumps([interval])}

    assert client.post(url, change).status_code == 302
    interval["apps"][0]["max_launches"] = "2"
    assert client.post(url, {**change, "intervals": json.dumps([interval])}).status_code == 409

    for machine in (remote, computer_record):
        machine.refresh_from_db()
        config = machine.current_config.decode()
        assert config.timezone == machine.timezone
        schedule, = config.schedules
        assert schedule.ident == schedule_record.pk
        row, = schedule.intervals
        assert row.ident == int(interval["id"])
        assert row.till == 1440
        assert row.weekdays == tuple(range(7))
        assert row.apps[0].max_launches == 0
        assert row.apps[0].max_time is None

def test_shared_schedule_publication_rolls_back_if_second_snapshot_fails(
    request_client: Callable[..., Client], user_create: Callable[..., User], computer_record: Computer,
    schedule_record: Schedule,
    read_account_draft: Callable[[HttpResponse], dict], url_account_limits: Callable[[int], str],
) -> None:
    client = request_client(user=user_create(attributes={"is_staff": True}))
    first = computer_record.accounts.get()
    first.schedule = schedule_record
    first.mode = "restrict"
    first.save()
    original = computer_record.materialize_config()
    second = Computer.objects.create(hostname="other", status="allowed")
    second.accounts.create(uid=first.uid, login="second", schedule=schedule_record, mode="restrict")
    damaged = second.materialize_config()
    ComputerConfig.objects.filter(pk=damaged.pk).update(payload=b"unreadable")
    url = url_account_limits(first.pk)
    draft = read_account_draft(client.get(url))
    interval, = draft["intervals"]
    interval["apps"][0]["max_time"] = "15"
    payload = {"mode": "restrict", "version": draft["version"], "scope": "all", "intervals": json.dumps([interval])}

    response = client.post(url, payload)

    assert response.status_code == 400
    computer_record.refresh_from_db()
    assert computer_record.current_config_id == original.pk
    assert ComputerConfig.objects.count() == 2
    assert schedule_record.intervals.get().apps.get().max_time == 3600
    damaged.save(update_fields=("payload",))
    assert client.post(url, payload).status_code == 302
    assert schedule_record.intervals.get().apps.get().max_time == 900

@pytest.mark.parametrize(("scope", "other_duration"), [("all", 900), ("copy", 3600)])
def test_detection_changes_remain_global_when_the_schedule_is_copied(
    request_client: Callable[..., Client], user_create: Callable[..., User], computer_record: Computer,
    schedule_record: Schedule, scope: str, other_duration: int,
    read_account_draft: Callable[[HttpResponse], dict], url_account_limits: Callable[[int], str],
) -> None:
    client = request_client(user=user_create(attributes={"is_staff": True}))
    account = computer_record.accounts.get()
    account.mode = "restrict"
    account.schedule = schedule_record
    account.save()
    other = Computer.objects.create(hostname="home", status="allowed")
    other.accounts.create(uid=account.uid, login="home", mode="restrict", schedule=schedule_record)
    application = Application.objects.get()
    computer_record.materialize_config()
    other.materialize_config()
    url = url_account_limits(account.pk)
    draft = read_account_draft(client.get(url))
    interval, = draft["intervals"]
    app, = interval["apps"]
    app["max_time"] = "15"
    app["detections"].append({
        "exe": "/browser/", "exe_match": "contains", "wnd_title": "^Lesson", "wnd_title_match": "regex",
    })

    response = client.post(url, {
        "mode": "restrict", "version": draft["version"], "scope": scope, "intervals": json.dumps([interval]),
    })

    assert response.status_code == 302
    account.refresh_from_db()
    assert (account.schedule_id == schedule_record.pk) == (scope == "all")
    assert Application.objects.get() == application

    for machine, duration in ((computer_record, 900), (other, other_duration)):
        machine.refresh_from_db()
        config = machine.current_config.decode()
        browser, = config.applications
        assert browser.ident == application.pk
        process, lesson = browser.detections
        assert process.prc_name == "browser"
        assert process.prc_name_match == "exact"
        assert (lesson.exe, lesson.exe_match, lesson.wnd_title, lesson.wnd_title_match) == (
            "/browser/", "contains", "^Lesson", "regex",
        )
        limit, = config.schedules[0].intervals[0].apps
        assert limit.application == browser.ident
        assert limit.max_time == duration

@pytest.mark.parametrize(("enabled", "seconds", "launches", "reason"), [
    (False, 600, 0, "paused"), (True, 600, 0, "blocked"), (True, 0, 5, "blocked"), (True, 90, None, "seconds"),
])
def test_quick_limit_does_not_override_complex_quotas(
    request_client: Callable[..., Client], user_create: Callable[..., User], computer_record: Computer,
    schedule_record: Schedule, activity_run_create: Callable[..., RunSnapshot],
    enabled: bool, seconds: int, launches: int | None, reason: str, url_quick_limit: Callable[[int, int], str],
) -> None:
    client = request_client(user=user_create(attributes={"is_staff": True}))
    account = computer_record.accounts.get()
    account.schedule = schedule_record
    account.save()
    interval = schedule_record.intervals.get()
    interval.apps.update(enabled=enabled, max_time=seconds, max_launches=launches)
    activity_run_create(
        account, kind="application", started=1_790_842_381, finished=None, duration=60, prc_name="browser",
    )
    run = ApplicationRun.objects.get(account=account)
    url = url_quick_limit(account.pk, run.pk)
    draft = client.get(url).json()
    candidate, = draft["applications"]
    message = candidate["quotas"][f"{interval.pk}"]["reason"]

    response = client.post(url, {
        "version": draft["version"], "application": candidate["id"], "interval": interval.pk,
        "minutes": "45", "detections": json.dumps(candidate["detections"]),
    })

    assert reason in message
    assert response.status_code == 400
    assert response.json()["error"] == message
    quota = interval.apps.get()
    assert (quota.enabled, quota.max_time, quota.max_launches) == (enabled, seconds, launches)
    assert not computer_record.configs.exists()

def test_quick_limit_publishes_global_rules_but_only_changes_the_selected_budget(
    request_client: Callable[..., Client], user_create: Callable[..., User], computer_record: Computer,
    schedule_record: Schedule, activity_run_create: Callable[..., RunSnapshot],
    url_quick_limit: Callable[[int, int], str],
) -> None:
    client = request_client(user=user_create(attributes={"is_staff": True}))
    account = computer_record.accounts.get()
    account.mode = "restrict"
    account.schedule = schedule_record
    account.save()
    browser = Application.objects.get()
    selected = schedule_record.intervals.get()
    selected.apps.update(max_launches=3)
    editor = Application.objects.create(name="Editor")
    editor.detections.create(app_id="desktop:editor")
    unchanged = selected.apps.create(application=editor, max_launches=1).build_client_config()
    weekend = schedule_record.intervals.create(weekdays=96, since=600, till=900)
    weekend.apps.create(application=browser, max_time=1200, max_launches=2)
    weekend_before = weekend.build_client_config()
    computer_record.materialize_config()
    other = Computer.objects.create(hostname="home", status="allowed")
    separate = Schedule.objects.create(name="Home")
    separate.intervals.create(weekdays=127, since=0, till=1440).apps.create(application=browser, max_time=600)
    other.accounts.create(uid=account.uid, login="home", mode="restrict", schedule=separate)
    other_before = other.materialize_config().decode()
    activity_run_create(
        account, kind="application", started=1_790_842_381, finished=None, duration=60, prc_name="browser",
    )
    run = ApplicationRun.objects.get(account=account)
    url = url_quick_limit(account.pk, run.pk)
    draft = client.get(url).json()
    candidate, = draft["applications"]
    assert candidate["quotas"][f"{selected.pk}"] == {"minutes": "60", "launches": "3", "reason": ""}
    candidate["detections"].append({"app_id": "flatpak:org.example.Browser"})

    response = client.post(url, {
        "version": draft["version"], "application": candidate["id"], "interval": selected.pk,
        "minutes": "45", "detections": json.dumps(candidate["detections"]),
    })

    assert response.status_code == 200
    assert response.json()["ok"]
    computer_record.refresh_from_db()
    other.refresh_from_db()
    local = computer_record.current_config.decode()
    remote = other.current_config.decode()
    assert remote.schedules == other_before.schedules
    assert remote.get_application(browser.pk) == local.get_application(browser.pk)
    assert remote.get_application(browser.pk).detections[1].app_id == "flatpak:org.example.Browser"
    updated, untouched = local.schedules[0].intervals
    assert untouched == weekend_before
    assert updated.ident == selected.pk
    assert updated.max_sessions == 3
    assert updated.break_duration == 7200
    changed, retained = updated.apps
    assert (changed.application, changed.max_time, changed.max_launches) == (browser.pk, 2700, 3)
    assert retained == unchanged
