"""Resolve application quotas against the shared detection catalogue."""

import hashlib
import json
from decimal import Decimal
from functools import cached_property
from typing import Annotated

from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _
from pydantic import BaseModel, ConfigDict, Field
from sanelib.protocol import DetectionRule as ClientDetectionRule

from ..models import Account, AccountMode, Application, AppLimit, DetectionRule

Identifier = Annotated[str, Field(pattern=r"^(?:[1-9][0-9]{0,18})?$")]

def format_minutes(seconds: int | None) -> str:
    """Retain second precision during a round trip through minute inputs."""
    return "" if seconds is None else f"{Decimal(seconds) / 60}"

class DraftApp(BaseModel):
    """Carry the entire recognition policy, including inactive limits."""

    model_config = ConfigDict(extra="forbid", strict=True)
    id: Identifier
    name: str = Field(min_length=1, max_length=160)
    enabled: bool = True
    max_time: str = Field(max_length=40)
    max_launches: str = Field(default="", pattern=r"^[0-9]{0,10}$")
    detections: list[ClientDetectionRule] = Field(min_length=1)

def dump_application(record: Application) -> dict:
    """Keep global identifiers as strings so JavaScript cannot round them."""
    application = record.build_client_config()
    return {
        "id": f"{application.ident}",
        "name": application.name,
        "detections": [rule.model_dump(mode="json") for rule in application.detections],
    }

def dump_app(limit: AppLimit) -> dict:
    """Combine the shared identity with the limits for one interval."""
    return {
        **dump_application(limit.application),
        "enabled": limit.enabled,
        "max_time": format_minutes(limit.max_time),
        "max_launches": "" if limit.max_launches is None else f"{limit.max_launches}",
    }

class DraftCatalogue:
    """Share lookups and newly created applications within one schedule transaction."""

    def __init__(self) -> None:
        self._submitted: dict[str, frozenset[ClientDetectionRule]] = {}
        self.changed: set[int] = set()

    @cached_property
    def _records(self) -> list[Application]:
        return list(Application.objects.prefetch_related("detections"))

    @cached_property
    def _entries(self) -> dict[str, tuple[Application, frozenset[ClientDetectionRule]]]:
        return {
            f"{application.pk}": (application, frozenset(application.build_client_config().detections))
            for application in self._records
        }

    def build_choices(self) -> dict:
        """Bind the application picker to the rules available when it opened."""
        entries = [dump_application(record) for record in self._records]
        version = hashlib.sha256(json.dumps(entries, sort_keys=True).encode()).hexdigest()
        return {"entries": entries, "version": version}

    def resolve(self, item: DraftApp) -> Application:
        """Never widen a limit to other alternatives or merge entries by display name."""
        rules = frozenset(item.detections)

        if not item.name.strip() or len(rules) != len(item.detections):
            raise ValidationError(_("Check the schedule and application limits."))

        if item.id:
            entry = self._entries.get(item.id)

            if entry is None or entry[0].name != item.name or self._submitted.setdefault(item.id, rules) != rules:
                raise ValidationError(_("Check the schedule and application limits."))

            if entry[1] != rules:
                self._replace_rules(entry[0], item)
                self.changed.add(entry[0].pk)

            return entry[0]

        matches = [(app, known) for app, known in self._entries.values() if not known.isdisjoint(rules)]

        if matches:

            if len(matches) != 1 or matches[0][1] != rules:
                raise ValidationError(
                    _("Some detection rules are already in use. Select an existing application from the list.")
                )

            return matches[0][0]

        application = Application.objects.create(name=item.name)
        self._replace_rules(application, item)
        return application

    def _replace_rules(self, application: Application, item: DraftApp) -> None:
        detections = []

        for rule in item.detections:
            detection = DetectionRule(application=application, **rule.model_dump(mode="json"))
            detection.full_clean(exclude=("application",))
            detections.append(detection)

        application.detections.all().delete()
        DetectionRule.objects.bulk_create(detections)
        self._entries[f"{application.pk}"] = application, frozenset(item.detections)

    def affected_computers(self) -> set[int]:
        """A detection change applies to other schedules, even for an explicit copy."""
        return set(Account.objects.filter(
            mode=AccountMode.RESTRICT, schedule__intervals__apps__application_id__in=self.changed,
        ).values_list("computer_id", flat=True))
