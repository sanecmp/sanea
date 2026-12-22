"""Tests for local operating-system accounts and their limits ownership."""

from typing import Any

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction

from sanea.core.models.account import Account
from sanea.core.models.computer import Computer


def test_new_account_is_not_observed(domain_payload: dict[str, Any]) -> None:
    computer = Computer.objects.create(hostname="another-laptop")
    account = Account.objects.create(
        computer=computer,
        uid=domain_payload["account"]["uid"],
        login=domain_payload["account"]["login"],
        name=domain_payload["account"]["name"],
    )

    assert account.mode == "disabled"
    assert account.schedule is None
    assert account.present is True

def test_identity_is_computer_and_uid(domain_graph: dict[str, Any]) -> None:
    account = domain_graph["account"]

    with pytest.raises(IntegrityError), transaction.atomic():
        Account.objects.create(
            computer=account.computer,
            uid=account.uid,
            login="renamed",
            name="Renamed",
        )

def test_restrictions_require_allowed_times(domain_graph: dict[str, Any]) -> None:
    account = domain_graph["account"]
    account.schedule = None

    with pytest.raises(ValidationError, match="Choose a schedule") as error:
        account.full_clean()

    assert "schedule" in error.value.message_dict

    account.schedule = domain_graph["schedule"]
    account.schedule.intervals.update(enabled=False)

    with pytest.raises(ValidationError, match="Choose a schedule"):
        account.full_clean()
