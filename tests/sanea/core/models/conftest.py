"""Data-backed fixtures for sanea core model tests."""

import json
from collections.abc import Callable
from typing import Any
from uuid import uuid4

import pytest

from sanea.core.models import (
    Account,
    ActivitySession,
    Application,
    ClientCommand,
    Computer,
    ComputerConfig,
    Person,
    Schedule,
)
from sanea.core.models.base import TimestampedModel


@pytest.fixture
def domain_payload(datafix_read: Callable[[str], str]) -> dict[str, Any]:
    """Load one complete representative domain graph."""
    return json.loads(datafix_read("domain.json"))

@pytest.fixture
def domain_graph(domain_payload: dict[str, Any]) -> dict[str, Any]:
    """Create and validate one complete account configuration graph."""
    computer = Computer(**domain_payload["computer"])
    computer.full_clean()
    computer.save()

    person = Person.objects.create(**domain_payload["person"])
    schedule = Schedule.objects.create(**domain_payload["schedule"])
    interval = schedule.intervals.create(**domain_payload["interval"])
    application = Application.objects.create(**domain_payload["application"])
    detection = application.detections.create(**domain_payload["detection"])
    quota = interval.apps.create(application=application, **domain_payload["quota"])
    account = Account(computer=computer, person=person, schedule=schedule, **domain_payload["account"])
    account.full_clean()
    account.save()

    return {
        "computer": computer,
        "person": person,
        "schedule": schedule,
        "account": account,
        "interval": interval,
        "application": application,
        "detection": detection,
        "quota": quota,
    }

@pytest.fixture
def representation_record(
    domain_graph: dict[str, Any],
) -> Callable[[str], tuple[TimestampedModel | ComputerConfig, str]]:
    """Create only the records needed by one string-representation scenario."""
    account = domain_graph["account"]
    computer = domain_graph["computer"]

    def create(kind: str) -> tuple[TimestampedModel | ComputerConfig, str]:

        if kind == "account":
            return account, f"{account.login} ({account.uid}@{account.computer_id})"

        if kind == "command":
            command = ClientCommand.objects.create(computer=computer, type="refresh")
            return command, f"{computer.pk} #{command.pk}: refresh"

        if kind == "config":
            config = computer.materialize_config()
            return config, f"{computer.pk} #{config.ident}"

        session = ActivitySession.objects.create(
            account=account, ident=uuid4(), revision=1, started=1_700_000_000, observed_at=1_700_000_000,
        )
        return session, f"{session.ident} ({account.pk})"

    return create
