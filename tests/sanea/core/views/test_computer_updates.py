"""Scheduling and cancelling updates from the commands page."""

from collections.abc import Callable
from datetime import timedelta
from typing import Any

from django.test import Client
from django.urls import reverse
from django.utils import timezone
from time_machine import TimeMachineFixture

from sanea.core.models import ClientCommand, Computer, GlobalUpdate, User


def test_computers_activate_replace_and_cancel_global_update(
    request_client: Callable[..., Client],
    user_create: Callable[..., User],
    computer_record: Computer,
    updates_payload: dict[str, Any],
    time_machine: TimeMachineFixture, url_computer_commands: str,
) -> None:
    staff_user = user_create(attributes={"is_staff": True})
    Computer.objects.create(hostname="blocked-pc", status="blocked")
    client = request_client(user=staff_user)
    form_data = {
        "__submit": "update",
        **updates_payload["valid"],
    }

    response = client.post(
        url_computer_commands,
        form_data,
        HTTP_HX_REQUEST="true",
        HTTP_HX_TRIGGER="update-save",
    )
    replacement_data = {
        **form_data,
        "version": "0.3.1",
    }
    time_machine.shift(1)
    replaced = client.post(
        url_computer_commands,
        replacement_data,
        HTTP_HX_REQUEST="true",
        HTTP_HX_TRIGGER="update-save",
    )
    commands = list(ClientCommand.objects.filter(status__isnull=True))
    content = response.content.decode()
    replaced_content = replaced.content.decode()
    updates = list(GlobalUpdate.objects.order_by("created", "pk"))

    assert response.status_code == 200
    assert len(commands) == 1
    assert commands[0].computer == computer_record
    assert commands[0].type == "update"
    assert commands[0].payload == {
        **updates_payload["valid"],
        "version": "0.3.1",
    }
    assert commands[0].status is None
    assert "Update queued for 1 computer." in content
    assert replaced.status_code == 200
    assert ClientCommand.objects.filter(status="cancelled").count() == 1
    assert len(updates) == 2
    assert updates[0].active is False
    assert updates[0].cancelled == timezone.now()
    assert updates[1].created == updates[0].created + timedelta(seconds=1)
    assert updates[1].active is True
    assert "Active update: sanex 0.3.1" in replaced_content
    assert f"id=\"command-{commands[0].pk}\"" in replaced_content
    assert "id=\"command-filter\"" in replaced_content
    assert "<header" not in replaced_content

    client.get(url_computer_commands, HTTP_HX_REQUEST="true", HTTP_HX_TRIGGER="update-cancel")
    assert GlobalUpdate.get_active() == updates[1]

    time_machine.shift(1)
    cancelled = client.post(
        url_computer_commands,
        {"__submit": "update_cancel"},
        HTTP_HX_REQUEST="true",
        HTTP_HX_TRIGGER="update-cancel",
    )

    assert cancelled.status_code == 200
    assert "The update was cancelled." in cancelled.content.decode()
    assert GlobalUpdate.get_active() is None
    assert ClientCommand.objects.filter(status="cancelled").count() == 2
    assert "id=\"command-history\"" in cancelled.content.decode()

def test_computers_reject_invalid_global_update(
    request_client: Callable[..., Client],
    user_create: Callable[..., User],
    computer_record: Computer,
    updates_payload: dict[str, Any], url_computer_commands: str,
) -> None:
    staff_user = user_create(attributes={"is_staff": True})

    response = request_client(user=staff_user).post(
        url_computer_commands,
        {"__submit": "update", **updates_payload["invalid"]},
        HTTP_HX_REQUEST="true",
        HTTP_HX_TRIGGER="update-save",
    )
    content = response.content.decode()

    assert response.status_code == 200
    assert "Enter a version number, for example 0.3.1." in content
    assert "For example: 0.3.1" in content
    assert "Schedule update" in content
    assert "index_url" not in content
    assert ClientCommand.objects.count() == 0

def test_history_filters_do_not_limit_update_recipients(
    request_client: Callable[..., Client], user_create: Callable[..., User],
    computer_record: Computer, updates_payload: dict[str, Any],
) -> None:
    other = Computer.objects.create(hostname="another-pc", status="allowed")
    client = request_client(user=user_create(attributes={"is_staff": True}))
    url = reverse("core:computer_commands", query={"command_computer": computer_record.pk})

    response = client.post(url, {"__submit": "update", **updates_payload["valid"]}, HTTP_HX_REQUEST="true")
    content = response.content.decode()

    assert response.status_code == 200
    assert "Update queued for 2 computers." in content
    assert f"id=\"command-{computer_record.commands.get().pk}\"" in content
    assert f"id=\"command-{other.commands.get().pk}\"" not in content
    assert f"<option value=\"{computer_record.pk}\" selected>" in content

    cancelled = client.post(url, {"__submit": "update_cancel"})

    assert cancelled.status_code == 302
    assert cancelled.url == url
    assert GlobalUpdate.get_active() is None
