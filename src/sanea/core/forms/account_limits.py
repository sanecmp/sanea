"""Weekly schedule editor for accounts and independent schedules."""

import hashlib
import json
from collections import Counter
from functools import cached_property
from typing import Annotated

from django import forms
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import F
from django.utils.translation import gettext_lazy as _
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from ...utils.schedule import format_clock, parse_clock
from ..models import Account, AccountMode, ApplicationRun, Computer, Interval, Schedule
from .activity_suggestions import RecognitionSuggestion, get_activity_suggestions
from .schedule_apps import DraftApp, DraftCatalogue, Identifier, dump_app, format_minutes

_ERROR = _("Check the schedule and application limits.")
_STALE = _("The rules changed. Reload the card before saving.")
_MAX_VALUE = 2_147_483_647

def parse_minutes(value: str, *, optional: bool = True) -> int | None:
    """Round to seconds, distinguishing a zero limit from an omitted one."""
    number = forms.DecimalField(min_value=0, max_digits=30, required=not optional).clean(value)

    if number is None:
        return None

    seconds = int((number * 60).to_integral_value())

    if seconds > _MAX_VALUE or (number and not seconds):
        raise ValidationError(_ERROR)

    return seconds

def parse_count(value: str) -> int | None:
    """Accept an optional, non-negative integer."""
    return forms.IntegerField(required=False, min_value=0, max_value=_MAX_VALUE).clean(value)

class DraftInterval(BaseModel):
    """One range of allowed hours and its own budgets."""

    model_config = ConfigDict(extra="forbid", strict=True)
    id: Identifier
    weekdays: int = Field(ge=1, le=127)
    since: str = Field(max_length=5)
    till: str = Field(max_length=5)
    enabled: bool = True
    quotas_enabled: bool = True
    max_duration: str = Field(max_length=40)
    max_sessions: str = Field(pattern=r"^[0-9]{0,10}$")
    break_duration: str = Field(max_length=40)
    apps: list[DraftApp] = Field(max_length=1000)

    def save(self, interval: Interval, catalogue: DraftCatalogue) -> int:
        """Keep existing identities so quota edits do not reset counters."""
        since = parse_clock(self.since)
        till = parse_clock(self.till, allow_24=True)

        if since >= till:
            raise ValidationError(_ERROR)

        interval.weekdays = self.weekdays
        interval.since, interval.till = since, till
        interval.enabled = self.enabled
        interval.quotas_enabled = self.quotas_enabled
        interval.max_sessions = parse_count(self.max_sessions)
        interval.max_duration = parse_minutes(self.max_duration)
        interval.break_duration = parse_minutes(self.break_duration, optional=False)
        interval.save()
        retained = set()

        for item in self.apps:
            duration = parse_minutes(item.max_time)
            launches = parse_count(item.max_launches)

            if duration is None and launches is None:
                raise ValidationError(_("Set at least one of maximum launches or maximum time."))

            application = catalogue.resolve(item)

            if application.pk in retained:
                raise ValidationError(_("This application is already listed in the same rule."))

            retained.add(application.pk)
            interval.apps.update_or_create(
                application=application,
                defaults={"max_time": duration, "max_launches": launches, "enabled": item.enabled},
            )

        interval.apps.exclude(application_id__in=retained).delete()
        return interval.pk

_INTERVALS = TypeAdapter(Annotated[list[DraftInterval], Field(min_length=1, max_length=1000)])

def dump_interval(row: Interval) -> dict:
    """Expose disabled rows as well: editing nearby intervals must not erase them."""
    return {
        "id": f"{row.pk}", "weekdays": row.weekdays, "enabled": row.enabled, "quotas_enabled": row.quotas_enabled,
        "since": format_clock(row.since), "till": format_clock(row.till),
        "max_sessions": "" if row.max_sessions is None else f"{row.max_sessions}",
        "max_duration": format_minutes(row.max_duration), "break_duration": format_minutes(row.break_duration),
        "apps": [dump_app(quota) for quota in row.apps.all()],
    }

def describe_account(account: Account) -> str:
    """Identify a recipient even when a person uses several computers."""
    labels = [account.computer.get_display_name(), account.login]

    if account.person_id:
        labels.insert(0, account.person.name)

    return " · ".join(labels)

def build_schedule_draft(schedule: Schedule | None, accounts: list[Account], account: Account | None = None) -> dict:
    """Bind the version to the rules and the assignment choices shown in this editor."""
    recipients = [row for row in accounts if schedule and row.schedule_id == schedule.pk]
    intervals = []

    if schedule:
        intervals = [dump_interval(row) for row in schedule.intervals.prefetch_related("apps__application__detections")]

    draft = {
        "mode": account.mode if account else AccountMode.RESTRICT, "schedule_name": schedule.name if schedule else "",
        "zones": sorted({row.computer.timezone for row in recipients if row.mode == AccountMode.RESTRICT}),
        "recipients": [describe_account(row) for row in recipients], "shared": len(recipients) > 1,
        "intervals": intervals,
    }
    owners = [
        (row.pk, row.person_id, row.mode, row.computer_id, row.computer.timezone, describe_account(row),
         row.schedule_id, row.schedule.name if row.schedule_id else "")
        for row in accounts
    ]
    target = (account.pk, account.person_id, account.computer.timezone) if account else None
    state = [target, schedule.pk if schedule else None, owners, draft]
    draft["version"] = hashlib.sha256(json.dumps(state, sort_keys=True).encode()).hexdigest()
    return draft

def build_draft(account: Account) -> dict:
    """Read the selected account's schedule, including suspended assignments."""
    schedule = account.schedule
    accounts = list(schedule.accounts.select_related("computer", "person").order_by("pk")) if schedule else []
    return build_schedule_draft(schedule, accounts, account)

class ScheduleForm(forms.Form):
    """Validate intervals and reconcile the same quota identities in both editors."""

    version = forms.CharField(max_length=64)
    catalogue_version = forms.CharField(max_length=64, required=False)
    intervals = forms.CharField(required=False)
    selected_app = ""
    account: Account | None = None

    @cached_property
    def suggestions(self) -> tuple[RecognitionSuggestion, ...]:
        """Scope activity to the account when editing from its card."""
        events = ApplicationRun.objects.all()

        if self.account:
            events = events.filter(account=self.account)

        return get_activity_suggestions(events)

    @property
    def app_choices(self) -> dict[str, str]:
        """Disambiguate applications with identical display names."""
        counts = Counter(item.name for item in self.suggestions)
        return {
            item.value: (
                f"{item.name} ({item.value})" if item.name and counts[item.name] > 1 else item.name or item.value
            )
            for item in self.suggestions
        }

    @property
    def app_processes(self) -> dict[str, str]:
        """Identify process exclusions for suggested applications."""
        return {item.value: item.process for item in self.suggestions if item.process}

    @cached_property
    def catalogue(self) -> dict:
        """Offer shared applications even before this account has reported a launch."""
        return DraftCatalogue().build_choices()

    def clean_intervals(self) -> list[DraftInterval]:
        """Accept only a complete draft when restrictions are being enabled."""
        value = self.cleaned_data["intervals"]

        if self.cleaned_data.get("mode", AccountMode.RESTRICT) != AccountMode.RESTRICT:

            if value:
                raise ValidationError(_ERROR)

            return []

        try:
            intervals = _INTERVALS.validate_json(value, strict=True)

        except ValueError:
            raise ValidationError(_ERROR) from None

        if not any(item.enabled for item in intervals):
            raise ValidationError(_("Add at least one allowed interval."))

        return intervals

    def _write_intervals(
        self, source: Schedule | None, fresh: dict, affected: set[int], *, name: str, copy: bool = False,
    ) -> Schedule:
        data = self.cleaned_data
        intervals = data["intervals"]
        existing = {f"{row.pk}": row for row in source.intervals.all()} if source else {}
        known_apps = {app["id"] for row in fresh["intervals"] for app in row["apps"]}
        known_apps.add(self.selected_app)

        catalogue = DraftCatalogue()
        additional = {app.id for item in intervals for app in item.apps if app.id} - known_apps

        if additional:

            if not data["catalogue_version"]:
                raise ValidationError(_ERROR)

            choices = catalogue.build_choices()

            if data["catalogue_version"] != choices["version"]:
                raise ValidationError(_STALE, code="stale")

            if additional.difference(entry["id"] for entry in choices["entries"]):
                raise ValidationError(_ERROR)

        schedule = source

        if not schedule or copy:
            schedule = Schedule.objects.create(name=name)

        retained = set()

        for item in intervals:
            original = existing.pop(item.id, None)

            if item.id and not original:
                raise ValidationError(_ERROR)

            interval = original if original and not copy else Interval(schedule=schedule)
            retained.add(item.save(interval, catalogue))

        schedule.intervals.exclude(pk__in=retained).delete()
        # Validate the final shape, not temporary overlaps while moving adjacent ranges.
        schedule.build_client_config()
        affected.update(catalogue.affected_computers())
        affected.update(schedule.accounts.filter(mode=AccountMode.RESTRICT).values_list("computer_id", flat=True))
        return schedule

class AccountLimitsForm(ScheduleForm):
    """Edit a schedule or attach another one with explicit scope for shared changes."""

    field_order = ("mode",)
    mode = forms.ChoiceField(choices=AccountMode)
    scope = forms.ChoiceField(choices=[("all", "all"), ("copy", "copy")], required=False)
    source = forms.IntegerField(min_value=1, max_value=2**63 - 1, required=False)
    source_version = forms.CharField(max_length=64, required=False)

    def __init__(self, *args: object, account: Account, selected_app: str = "", **kwargs: object) -> None:
        super().__init__(*args, **kwargs)
        self.account = account
        self.selected_app = selected_app

    @cached_property
    def draft(self) -> dict:
        """Return the initial values for the editor."""
        return build_draft(self.account)

    def clean(self) -> dict:
        """Reject a partial or out-of-context source selection."""
        data = super().clean()

        if bool(data.get("source")) != bool(data.get("source_version")):
            raise ValidationError(_ERROR)

        if data.get("mode") != AccountMode.RESTRICT and (data.get("source") or data.get("scope")):
            raise ValidationError(_ERROR)

        return data

    def _save_schedule(self, account: Account, fresh: dict, affected: set[int]) -> Schedule:
        data = self.cleaned_data
        source = account.schedule

        if data["source"]:
            source = Schedule.objects.filter(pk=data["source"]).first()

            if not source or source.pk == account.schedule_id:
                raise ValidationError(_STALE, code="stale")

            fresh = build_schedule_draft(source, get_schedule_accounts())

            if fresh["version"] != data["source_version"]:
                raise ValidationError(_STALE, code="stale")

        intervals = data["intervals"]
        changed = fresh["intervals"] != [item.model_dump(mode="json") for item in intervals]
        shared = bool(data["source"]) or fresh["shared"]

        if shared and not data["scope"] and (data["source"] or changed):
            raise ValidationError(_STALE, code="stale")

        copy = data["scope"] == "copy"

        if copy and not shared:
            raise ValidationError(_ERROR)

        if not changed and not copy:
            return source

        name = f"{account.login} @ {account.computer.hostname}"[:160]

        if not source or copy:
            names = {value.casefold() for value in Schedule.objects.values_list("name", flat=True)}
            base = name
            number = 1

            while name.casefold() in names:
                number += 1
                suffix = f" ({number})"
                name = base[:160 - len(suffix)] + suffix

        return self._write_intervals(source, fresh, affected, name=name, copy=copy)

    @transaction.atomic
    def save(self) -> None:
        """SQLite BEGIN IMMEDIATE reserves the writer before either version is checked."""
        data = self.cleaned_data
        account = Account.objects.select_related("computer", "schedule").filter(pk=self.account.pk).first()

        if not account:
            raise ValidationError(_STALE, code="stale")

        fresh = build_draft(account)

        if data["version"] != fresh["version"]:
            raise ValidationError(_STALE, code="stale")

        affected = {account.computer_id}

        if data["mode"] == AccountMode.RESTRICT:
            account.schedule = self._save_schedule(account, fresh, affected)

        account.mode = data["mode"]
        account.full_clean(exclude=("computer", "uid", "login", "name", "present", "person"))
        account.save(update_fields=("schedule", "mode", "updated"))
        Computer.materialize_configs(affected)

def get_schedule_accounts() -> list[Account]:
    """Keep individual computers selectable even for the same person."""
    return list(Account.objects.select_related("person", "computer", "schedule").order_by(
        F("person__name").asc(nulls_last=True), "person_id", "pk",
    ))

class NamedScheduleForm(ScheduleForm):
    """Save one schedule independently of the accounts currently using it."""

    name = forms.CharField(max_length=160)
    targets = forms.JSONField(required=False)

    def __init__(self, *args: object, schedule: Schedule | None, **kwargs: object) -> None:
        super().__init__(*args, **kwargs)
        self.schedule = schedule

    @cached_property
    def accounts(self) -> list[Account]:
        """Read the choices once for the form and its revision."""
        return get_schedule_accounts()

    @cached_property
    def draft(self) -> dict:
        """Use the same account snapshot as the checkboxes."""
        return build_schedule_draft(self.schedule, self.accounts)

    def clean_targets(self) -> set[str]:
        """Require an explicit list, including when removing the last assignment."""
        targets = self.cleaned_data["targets"]

        if not isinstance(targets, list) or not all(isinstance(value, str) for value in targets):
            raise ValidationError(_ERROR)

        return set(targets)

    @transaction.atomic
    def save(self) -> None:
        """Publish the batch only if all displayed assignments are still current."""
        data = self.cleaned_data
        schedule = Schedule.objects.filter(pk=self.schedule.pk).first() if self.schedule else None
        accounts = get_schedule_accounts()
        fresh = build_schedule_draft(schedule, accounts)

        if data["version"] != fresh["version"] or (self.schedule and not schedule):
            raise ValidationError(_STALE, code="stale")

        targets = data["targets"]

        if targets.difference(f"{row.pk}" for row in accounts):
            raise ValidationError(_ERROR)

        name = data["name"]

        if name != fresh["schedule_name"]:
            others = Schedule.objects.exclude(pk=schedule.pk if schedule else None)

            if any(other.casefold() == name.casefold() for other in others.values_list("name", flat=True)):
                raise ValidationError(_("A schedule with this name already exists."))

            if schedule:
                schedule.name = name
                schedule.save(update_fields=("name", "updated"))

        affected = set()

        if not schedule or fresh["intervals"] != [item.model_dump(mode="json") for item in data["intervals"]]:
            schedule = self._write_intervals(schedule, fresh, affected, name=name)

        for row in accounts:
            selected = f"{row.pk}" in targets
            active = row.schedule_id == schedule.pk and row.mode == AccountMode.RESTRICT

            if active == selected:
                continue

            row.mode = AccountMode.RESTRICT if selected else AccountMode.OBSERVE
            row.schedule = schedule if selected else None
            row.save(update_fields=("schedule", "mode", "updated"))
            affected.add(row.computer_id)

        Computer.materialize_configs(affected)
