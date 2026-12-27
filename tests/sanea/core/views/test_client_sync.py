"""Tests for the authenticated sanex control endpoint."""

import json
from collections.abc import Callable
from copy import deepcopy
from typing import Any

import pytest
from django.http import HttpResponse
from django.test import Client
from django.utils import timezone
from sanelib.protocol import UpdateCommandPayload
from time_machine import TimeMachineFixture

from sanea.core.models import Account, ClientCommand, CommandStatus, Computer, ComputerConfig, GlobalUpdate


def test_sync_requires_private_verified_certificate_identity(
    request_client: Callable[..., Client],
    computer_record: Computer,
    client_sync_payload: dict[str, Any], url_client_sync: str,
) -> None:
    client = request_client()
    payload = client_sync_payload["request"]

    missing = client.post(
        url_client_sync,
        json.dumps(payload),
        content_type="application/json",
    )
    forged_header = client.post(
        url_client_sync,
        json.dumps(payload),
        content_type="application/json",
        HTTP_X_CLIENT_CERTIFICATE_FINGERPRINT=computer_record.certificate_fingerprint,
    )

    assert missing.status_code == 403
    assert forged_header.status_code == 403
    assert computer_record.configs.get().pk == client_sync_payload["request"]["config_ident"]

def test_sync_rejects_blocked_computer(
    request_client: Callable[..., Client],
    computer_record: Computer,
    client_sync_payload: dict[str, Any], post_sync: Callable[..., HttpResponse],
) -> None:
    computer_record.status = "blocked"
    computer_record.save(update_fields=("status", "updated"))

    response = post_sync(
        request_client(),
        computer_record,
        client_sync_payload["request"],
    )

    assert response.status_code == 403
    assert computer_record.configs.get().pk == client_sync_payload["request"]["config_ident"]

@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("accounts", None),
        ("config_ident", "1"),
        ("config_ident", None),
        ("config_ident", -1),
    ],
)
def test_sync_rejects_invalid_request(
    request_client: Callable[..., Client],
    computer_record: Computer,
    client_sync_payload: dict[str, Any],
    field: str,
    value: object, post_sync: Callable[..., HttpResponse],
) -> None:
    payload = deepcopy(client_sync_payload["request"])
    payload[field] = value

    response = post_sync(request_client(), computer_record, payload)

    assert response.status_code == 422
    assert computer_record.configs.get().pk == client_sync_payload["request"]["config_ident"]

def test_sync_updates_computer_and_complete_account_snapshot(
    request_client: Callable[..., Client],
    computer_record: Computer,
    client_sync_payload: dict[str, Any], post_sync: Callable[..., HttpResponse],
) -> None:
    existing = computer_record.accounts.get(uid=1001)
    stale = Account.objects.create(
        computer=computer_record,
        uid=1003,
        login="old",
        name="Old account",
        mode="observe",
    )

    response = post_sync(
        request_client(),
        computer_record,
        client_sync_payload["request"] | {"diagnostics": {"uptime": 120}},
    )
    body = response.json()
    computer_record.refresh_from_db()
    existing.refresh_from_db()
    stale.refresh_from_db()
    created = computer_record.accounts.get(uid=1002)

    assert response.status_code == 200
    assert computer_record.hostname == "child-laptop"
    assert computer_record.version == "0.2.0"
    assert computer_record.last_ip == "192.168.1.77"
    assert computer_record.last_seen is not None
    assert existing.login == "child"
    assert existing.name == "Alex"
    assert existing.mode == "observe"
    assert existing.present is True
    assert created.mode == "disabled"
    assert created.present is True
    assert stale.present is False
    assert body["config"]["ident"] == computer_record.current_config_id
    assert [account["uid"] for account in body["config"]["accounts"]] == [
        1001,
        1002,
        1003,
    ]
    assert body["commands"] == []

def test_sync_omitted_accounts_keeps_registry_and_matching_config_is_not_sent(
    request_client: Callable[..., Client],
    computer_record: Computer,
    client_sync_payload: dict[str, Any], post_sync: Callable[..., HttpResponse],
) -> None:
    client = request_client()
    payload = deepcopy(client_sync_payload["request"])
    payload.pop("accounts")

    first = post_sync(client, computer_record, payload)
    assert first.json()["config"] is None
    second = post_sync(client, computer_record, payload)
    computer_record.refresh_from_db()

    assert first.status_code == 200
    assert second.status_code == 200
    assert second.json() == {"config": None, "commands": []}
    assert computer_record.accounts.get().present is True
    assert computer_record.applied_config_id == payload["config_ident"]
    assert computer_record.get_config_delivery_status() == "applied"
    assert ComputerConfig.objects.count() == 1

def test_repeated_acknowledgement_keeps_config_in_transit(
    request_client: Callable[..., Client],
    computer_record: Computer,
    client_sync_payload: dict[str, Any], post_sync: Callable[..., HttpResponse],
) -> None:
    client = request_client()
    payload = deepcopy(client_sync_payload["request"])
    first = post_sync(client, computer_record, payload).json()["config"]["ident"]
    payload["config_ident"] = first
    computer_record.sync_interval += 1
    computer_record.save(update_fields=("sync_interval",))
    second = post_sync(client, computer_record, payload).json()["config"]["ident"]
    computer_record.sync_interval += 1
    computer_record.save(update_fields=("sync_interval",))
    third = computer_record.materialize_config()

    repeated = post_sync(client, computer_record, payload)
    payload["config_ident"] = second
    delayed = post_sync(client, computer_record, payload)

    assert repeated.json()["config"]["ident"] == third.pk
    assert delayed.status_code == 200
    assert delayed.json()["config"]["ident"] == third.pk

    payload["config_ident"] = third.pk
    assert post_sync(client, computer_record, payload).json()["config"] is None
    assert computer_record.configs.get().pk == third.pk

def test_sync_delivers_commands_and_idempotently_accepts_result(
    request_client: Callable[..., Client],
    computer_record: Computer,
    client_sync_payload: dict[str, Any],
    time_machine: TimeMachineFixture, post_sync: Callable[..., HttpResponse],
) -> None:
    command = ClientCommand.objects.create(
        computer=computer_record,
        type="update",
        payload={
            "version": "0.3.0",
        },
    )
    client = request_client()
    payload = deepcopy(client_sync_payload["request"])
    payload.pop("accounts")

    pending_response = post_sync(client, computer_record, payload)
    assert pending_response.json()["config"] is None
    payload["command_results"] = [
        {"ident": command.pk, "status": "done", "error": None}
    ]
    completed_at = timezone.now()
    completed_response = post_sync(client, computer_record, payload)
    time_machine.shift(30)
    repeated_response = post_sync(client, computer_record, payload)
    command.refresh_from_db()

    assert pending_response.json()["commands"] == [
        {
            "ident": command.pk,
            "type": "update",
            "payload": command.payload,
        }
    ]
    assert completed_response.status_code == 200
    assert completed_response.json() == {"config": None, "commands": []}
    assert repeated_response.status_code == 200
    assert command.status == CommandStatus.DONE
    assert command.error is None
    assert command.completed == completed_at

def test_sync_joins_computer_to_active_global_update(
    request_client: Callable[..., Client],
    computer_record: Computer,
    client_sync_payload: dict[str, Any],
    updates_payload: dict[str, Any], post_sync: Callable[..., HttpResponse],
) -> None:
    computer_record.status = "blocked"
    computer_record.save(update_fields=("status", "updated"))
    update = GlobalUpdate.activate(
        UpdateCommandPayload.model_validate(updates_payload["valid"])
    ).update
    computer_record.status = "allowed"
    computer_record.save(update_fields=("status", "updated"))
    payload = deepcopy(client_sync_payload["request"])
    payload.pop("accounts")

    response = post_sync(request_client(), computer_record, payload)
    command = ClientCommand.objects.get(
        computer=computer_record,
        global_update=update,
    )

    assert response.status_code == 200
    assert response.json()["commands"] == [
        {
            "ident": command.pk,
            "type": "update",
            "payload": updates_payload["valid"],
        }
    ]

    payload["version"] = updates_payload["valid"]["version"]
    payload["command_results"] = [
        {"ident": command.pk, "status": "done", "error": None}
    ]
    completed = post_sync(request_client(), computer_record, payload)
    payload["version"] = "0.2.0"
    payload["command_results"] = []
    downgraded = post_sync(request_client(), computer_record, payload)

    assert completed.json()["commands"] == []
    assert len(downgraded.json()["commands"]) == 1
    assert downgraded.json()["commands"][0]["ident"] != command.pk

def test_failed_update_waits_for_manual_retry(
    request_client: Callable[..., Client],
    computer_record: Computer,
    client_sync_payload: dict[str, Any], post_sync: Callable[..., HttpResponse],
) -> None:
    update = GlobalUpdate.activate(UpdateCommandPayload(version="1.5")).update
    command = update.commands.get(computer=computer_record)
    payload = deepcopy(client_sync_payload["request"])
    payload["command_results"] = [
        {"ident": command.pk, "status": "failed", "error": "UMA update outcome unknown"}
    ]

    response = post_sync(request_client(), computer_record, payload)
    payload["command_results"] = []
    next_response = post_sync(request_client(), computer_record, payload)

    assert response.json()["commands"] == next_response.json()["commands"] == []
    retry = command.repeat()
    assert retry.created
    assert post_sync(request_client(), computer_record, payload).json()["commands"] == [
        {"ident": retry.command.pk, "type": "update", "payload": {"version": "1.5"}}
    ]

def test_sync_rejects_unknown_command_result_without_partial_update(
    request_client: Callable[..., Client],
    computer_record: Computer,
    client_sync_payload: dict[str, Any], post_sync: Callable[..., HttpResponse],
) -> None:
    original_hostname = computer_record.hostname
    payload = deepcopy(client_sync_payload["request"])
    payload.pop("accounts")
    payload["command_results"] = [
        {"ident": 999999, "status": "failed", "error": "unknown"}
    ]

    response = post_sync(request_client(), computer_record, payload)
    computer_record.refresh_from_db()

    assert response.status_code == 422
    assert computer_record.applied_config_id is None
    assert computer_record.hostname == original_hostname
    assert computer_record.last_ip == "192.168.1.42"
    assert computer_record.configs.get().pk == client_sync_payload["request"]["config_ident"]

def test_sync_rejects_unrecognized_config_ident(
    request_client: Callable[..., Client],
    computer_record: Computer,
    client_sync_payload: dict[str, Any], post_sync: Callable[..., HttpResponse],
) -> None:
    payload = deepcopy(client_sync_payload["request"])
    payload.pop("accounts")
    payload["config_ident"] = 999999

    response = post_sync(request_client(), computer_record, payload)
    computer_record.refresh_from_db()

    assert response.status_code == 422
    assert computer_record.applied_config_id is None
    assert computer_record.last_ip == "192.168.1.42"
    assert computer_record.configs.get().pk == client_sync_payload["request"]["config_ident"]
