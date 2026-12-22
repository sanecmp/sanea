"""Profile and exclusion actions shared by the simplified management screens."""

import json
from collections.abc import Callable

import pytest
from django.http import HttpResponse
from django.test import Client
from django.urls import reverse
from sanelib.protocol import ActivityBatch

from sanea.core.models import Computer, Person, PrcExclusion, Schedule, User
from sanea.core.services.client_activity import store_activity_batch


@pytest.mark.parametrize("route", ["assign_user", "save_exclusions"])
def test_workspace_edits_require_staff_and_post(
    request_client: Callable[..., Client], user_create: Callable[..., User], route: str,
) -> None:
    url = reverse(f"core:{route}")
    assert request_client().post(url).status_code == 302
    user = user_create()
    client = request_client(user=user)
    assert client.post(url).status_code == 403

    user.is_staff = True
    user.save(update_fields=("is_staff",))
    assert client.get(url).status_code == 405

def test_reassigning_a_user_preserves_rules_and_detects_concurrent_changes(
    request_client: Callable[..., Client], user_create: Callable[..., User], computer_record: Computer,
    schedule_record: Schedule,
    read_account_draft: Callable[[HttpResponse], dict], url_account_limits: Callable[[int], str],
) -> None:
    account = computer_record.accounts.get()
    account.schedule = schedule_record
    account.save()
    person = Person.objects.create(name="Artist")
    client = request_client(user=user_create(attributes={"is_staff": True}))
    url = reverse("core:assign_user")
    limits_url = url_account_limits(account.pk)
    draft = read_account_draft(client.get(limits_url))
    payload = {"account": account.pk, "previous": "", "person": person.pk}

    assert client.post(url, payload).json()["id"] == person.pk
    assert client.post(limits_url, {"mode": "disabled", "version": draft["version"]}).status_code == 409
    assert client.post(url, {**payload, "person": ""}).status_code == 409
    account.refresh_from_db()
    assert account.person == person
    assert account.schedule == schedule_record

    created = client.post(url, {"account": account.pk, "previous": person.pk, "name": "Designer"})
    account.refresh_from_db()
    assert account.person_id == created.json()["id"]
    assert account.person.name == "Designer"
    assert client.post(url, {**payload, "previous": account.person_id, "person": ""}).status_code == 200
    account.refresh_from_db()
    assert account.person is None
    assert account.schedule == schedule_record

def test_create_profile_with_a_free_account(
    request_client: Callable[..., Client], user_create: Callable[..., User], computer_record: Computer,
    url_people: str,
) -> None:
    account = computer_record.accounts.get()
    client = request_client(user=user_create(attributes={"is_staff": True}))
    payload = {"__submit": "person", "person": "new", "person-name": "Designer", "person-account": account.pk}
    url = url_people

    assert client.post(url, payload).status_code == 302
    account.refresh_from_db()
    assert account.person.name == "Designer"
    assert client.post(url, {**payload, "person-name": "Other profile"}).status_code == 200
    assert not Person.objects.filter(name="Other profile").exists()

def test_exclusion_dialog_validates_the_whole_list_before_publishing(
    request_client: Callable[..., Client], user_create: Callable[..., User], computer_record: Computer,
) -> None:
    client = request_client(user=user_create(attributes={"is_staff": True}))
    url = reverse("core:save_exclusions")
    previous = PrcExclusion.get_names()
    config = computer_record.materialize_config()
    payload = {"previous": json.dumps(previous), "names": json.dumps(["player", "editor"])}

    for invalid in (["player", "player"], ["  "], ["z" * 16], [1]):
        assert client.post(url, {**payload, "names": json.dumps(invalid)}).status_code == 400
        assert PrcExclusion.get_names() == previous

    assert client.post(url, payload).json()["names"] == ["editor", "player"]
    assert client.post(url, {**payload, "names": "[]"}).status_code == 400
    assert PrcExclusion.get_names() == ("editor", "player")
    computer_record.refresh_from_db()
    assert computer_record.current_config_id != config.pk

def test_application_shortcut_does_not_cross_account_boundaries(
    request_client: Callable[..., Client], user_create: Callable[..., User], computer_record: Computer,
    client_activity: ActivityBatch,
    url_account_limits: Callable[[int], str], url_quick_limit: Callable[[int, int], str],
) -> None:
    account = computer_record.accounts.get()
    other = computer_record.accounts.create(uid=3001, login="other", mode="observe")
    store_activity_batch(account, client_activity)
    client = request_client(user=user_create(attributes={"is_staff": True}))
    launch = account.applicationrun_set.get()
    query = {"from": "activity", "filters": "period=7-days"}
    card = client.get(url_account_limits(account.pk), query).content.decode()
    own = client.get(url_quick_limit(account.pk, launch.pk))
    unrelated = client.get(url_quick_limit(other.pk, launch.pk))

    assert own.status_code == 200
    assert "yandex_browser" in own.content.decode()
    assert f"href=\"{reverse("core:dashboard", query={"period": "7-days"})}\"" in card
    assert unrelated.status_code == 404
