"""Tests for people management."""

from collections.abc import Callable
from typing import Any
from urllib.parse import urlencode

import pytest
from django.http import HttpResponse
from django.test import Client

from sanea.core.models import Computer, Person, Schedule, User


def test_people_requires_management_user(
    request_client: Callable[..., Client], user_create: Callable[..., User], url_sign_in: str, url_people: str,
) -> None:
    anonymous_response = request_client().get(url_people)
    regular_response = request_client(user=user_create()).get(url_people)

    assert anonymous_response.status_code == 302
    assert anonymous_response.url.startswith(url_sign_in)
    assert regular_response.status_code == 403

def test_people_lists_domain_records(
    request_client: Callable[..., Client],
    user_create: Callable[..., User],
    person_record: Person, url_people: str,
) -> None:
    staff_user = user_create(attributes={"is_staff": True})

    response = request_client(user=staff_user).get(url_people)
    content = response.content.decode()

    assert response.status_code == 200
    assert person_record.name in content
    assert "No accounts linked" in content
    assert "Limits templates" not in content
    assert "<table" not in content
    assert "id=\"person-add\"" in content
    add_button = content.split("id=\"person-add\"", 1)[1].split("</a>", 1)[0]
    assert add_button.index("<use href=\"#icon-plus\">") < add_button.index("Add user")
    assert f"hx-get=\"{url_people + "?" + urlencode({"person": "new"})}\"" in content
    assert "sanea/js/editor-dialog.js" in content
    assert "vendor/flatpickr/" not in content
    assert "sanea/js/period-picker.js" not in content
    assert "<dialog id=\"person-dialog\" class=\"modal\"" in content
    assert "person-propagate-" not in content
    assert f"aria-label=\"Rename: {person_record.name}\"" in content
    assert "<use href=\"#icon-edit\">" in content

def test_people_links_user_to_the_combined_limits_card(
    request_client: Callable[..., Client],
    user_create: Callable[..., User],
    person_record: Person,
    computer_record: Computer, url_people: str, url_account_limits: Callable[[int], str],
) -> None:
    account = computer_record.accounts.get()
    account.person = person_record
    account.save(update_fields=("person", "updated"))
    second = computer_record.accounts.create(uid=3001, login="second-login", person=person_record)
    staff_user = user_create(attributes={"is_staff": True})

    response = request_client(user=staff_user).get(url_people)
    content = response.content.decode()

    assert response.status_code == 200
    assert content.count(f">{person_record.name}</") == 1
    assert content.index(f"id=\"person-edit-{person_record.pk}\"") < content.index("Configure")
    assert computer_record.get_display_name() in content

    for linked in (account, second):
        assert f"href=\"{url_account_limits(linked.pk)}\"" in content
        assert linked.login in content

def test_people_uses_user_terminology_in_russian(
    request_client: Callable[..., Client], user_create: Callable[..., User], url_people: str,
) -> None:
    client = request_client(user=user_create(attributes={"is_staff": True}))

    response = client.get(url_people, HTTP_ACCEPT_LANGUAGE="ru")

    assert response.status_code == 200
    assert "<h1>Пользователи</h1>" in response.content.decode()
    assert "Добавить пользователя" in response.content.decode()

def test_people_ajax_create_and_update(
    request_client: Callable[..., Client],
    user_create: Callable[..., User],
    person_record: Person,
    people_payload: dict[str, Any], url_people: str,
) -> None:
    staff_user = user_create(attributes={"is_staff": True})
    client = request_client(user=staff_user)
    ajax_headers = {
        "HTTP_HX_REQUEST": "true",
        "HTTP_HX_TRIGGER": "person-save",
    }

    editor_response = client.get(
        url_people, {"person": "new"},
        HTTP_HX_REQUEST="true",
        HTTP_HX_TRIGGER="person-add",
    )
    assert editor_response.status_code == 200
    assert "name=\"person-name\"" in editor_response.content.decode()

    restored = client.get(
        url_people, {"person": "new"},
        HTTP_HX_REQUEST="true", HTTP_HX_TRIGGER="person-add", HTTP_HX_HISTORY_RESTORE_REQUEST="true",
    )
    assert "<h1>Users</h1>" in restored.content.decode()
    assert "id=\"person-dialog\"" in restored.content.decode()

    create_response = client.post(
        url_people,
        {
            "__submit": "person",
            "person": "new",
            "person-name": people_payload["created"]["name"],
        },
        **ajax_headers,
    )
    create_content = create_response.content.decode()

    assert create_response.status_code == 200
    assert people_payload["created"]["name"] in create_content
    assert "hx-swap-oob=\"outerHTML\"" in create_content
    assert Person.objects.filter(name=people_payload["created"]["name"]).exists()

    update_response = client.post(
        url_people,
        {
            "__submit": "person",
            "person": f"{person_record.pk}",
            "person-name": people_payload["renamed"]["name"],
        },
        **ajax_headers,
    )
    person_record.refresh_from_db()

    assert update_response.status_code == 200
    assert person_record.name == people_payload["renamed"]["name"]

def test_people_name_changes_preserve_account_schedule(
    request_client: Callable[..., Client],
    user_create: Callable[..., User],
    person_record: Person,
    schedule_record: Schedule,
    computer_record: Computer,
    read_account_draft: Callable[[HttpResponse], dict], url_people: str, url_account_limits: Callable[[int], str],
) -> None:
    staff_user = user_create(attributes={"is_staff": True})
    account = computer_record.accounts.get()
    account.person = person_record
    account.schedule = schedule_record
    account.mode = "restrict"
    account.save(update_fields=("person", "schedule", "mode", "updated"))
    client = request_client(user=staff_user)
    url = url_account_limits(account.pk)
    before = read_account_draft(client.get(url))

    response = client.post(
        url_people,
        {
            "__submit": "person",
            "person": f"{person_record.pk}",
            "person-name": "New name",
        },
        HTTP_HX_REQUEST="true",
        HTTP_HX_TRIGGER="person-save",
    )
    person_record.refresh_from_db()
    account.refresh_from_db()

    assert response.status_code == 200
    assert person_record.name == "New name"
    assert account.schedule == schedule_record
    after = read_account_draft(client.get(url))
    assert "New name" in after["recipients"][0]
    assert after["version"] != before["version"]
    assert after["intervals"] == before["intervals"]

@pytest.mark.parametrize("partial", [False, True], ids=["ordinary", "ajax"])
def test_people_editor_keeps_invalid_values_and_cancel_does_not_save(
    request_client: Callable[..., Client],
    user_create: Callable[..., User],
    person_record: Person,
    partial: bool, url_people: str,
) -> None:
    client = request_client(user=user_create(attributes={"is_staff": True}))
    ajax_headers = {"HTTP_HX_REQUEST": "true", "HTTP_HX_TRIGGER": "person-save"} if partial else {}
    previous_name = person_record.name

    response = client.post(
        url_people,
        {"__submit": "person", "person": person_record.pk, "person-name": ""},
        **ajax_headers,
    )
    content = response.content.decode()

    assert response.status_code == 200
    assert "id=\"person-save\"" in content
    assert "This field is required." in content
    assert "id=\"person-dialog-title\"" in content
    assert "person-limits_tpl" not in content
    assert "prepare_template" not in content

    cancel_headers = {"HTTP_HX_REQUEST": "true", "HTTP_HX_TRIGGER": "person-cancel"} if partial else {}
    cancelled = client.get(url_people, **cancel_headers)
    person_record.refresh_from_db()

    assert cancelled.status_code == 200
    assert "id=\"person-save\"" not in cancelled.content.decode()
    assert person_record.name == previous_name

def test_people_can_add_person_without_javascript(
    request_client: Callable[..., Client],
    user_create: Callable[..., User], url_people: str,
) -> None:
    client = request_client(user=user_create(attributes={"is_staff": True}))

    editor = client.get(url_people, {"person": "new"})

    assert editor.status_code == 200
    assert "aria-labelledby=\"person-dialog-title\" open>" in editor.content.decode()
    assert "id=\"person-save\"" in editor.content.decode()
    assert "name=\"prepare_template\"" not in editor.content.decode()

    response = client.post(
        url_people,
        {"__submit": "person", "person": "new", "person-name": "Synthetic person"},
    )

    assert response.status_code == 302
    assert response.url == url_people
    assert Person.objects.filter(name="Synthetic person").exists()
