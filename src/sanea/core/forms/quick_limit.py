"""Limit one reported application through the ordinary schedule transaction."""

import hashlib
import json
from functools import cached_property

from django import forms
from django.core.exceptions import ValidationError
from django.utils.translation import gettext as _

from ..models import Application, ApplicationRun, ApplicationUsage, DetectionRule, MatchType
from .account_limits import AccountLimitsForm, build_draft, describe_account
from .schedule_apps import dump_application


def matches_run(rule: DetectionRule, run: ApplicationRun | ApplicationUsage) -> bool:
    """Confirm only conditions supported by recorded facts, without executing user regexes."""

    if rule.wnd_title or (rule.app_id and rule.app_id != run.app_id):
        return False

    for expected, method, actual in (
        (rule.prc_name, rule.prc_name_match, run.prc_name), (rule.exe, rule.exe_match, run.exe),
    ):

        if expected is None:
            continue

        if method == MatchType.EXACT and actual == expected:
            continue

        if method == MatchType.CONTAINS and expected in actual:
            continue

        return False

    return True

def describe_days(mask: int) -> str:
    """Describe a day mask in the interface language."""
    presets = {31: _("Weekdays"), 96: _("Weekends"), 127: _("Every day")}
    names = (_("Mon"), _("Tue"), _("Wed"), _("Thu"), _("Fri"), _("Sat"), _("Sun"))
    return presets.get(mask) or ", ".join(name for day, name in enumerate(names) if mask & (1 << day))

def describe_interval(weekdays: int, since: str, till: str) -> str:
    """Include both local bounds of the selectable interval."""
    return f"{describe_days(weekdays)} · {since}–{till}"  # noqa: RUF001 - en dash is the intended interval separator

def describe_quota(app: dict) -> dict:
    """Explain limits that cannot be changed by editing whole minutes alone."""
    minutes = app["max_time"]
    launches = app["max_launches"]
    reason = ""

    if not app["enabled"]:
        reason = _("This limit is paused. Resume it in the schedule.")

    elif launches == "0" or minutes == "0":
        reason = _("This application is blocked. Change the limit in the schedule.")

    elif minutes and not minutes.isdecimal():
        reason = _("This limit includes seconds. Change it in the schedule.")

    return {"minutes": minutes, "launches": launches, "reason": reason}

def find_applications(run: ApplicationRun, intervals: list[dict]) -> list[dict]:
    """Offer all confirmed alternatives, never infer an application from its label."""
    result = []

    for application in Application.objects.prefetch_related("detections"):

        if not any(matches_run(rule, run) for rule in application.detections.all()):
            continue

        ident = f"{application.pk}"
        result.append({
            **dump_application(application),
            "quotas": {
                row["id"]: describe_quota(app) for row in intervals for app in row["apps"] if app["id"] == ident
            },
        })

    if result:
        return result

    if run.app_id:
        detection = {"app_id": run.app_id}

    elif run.prc_name:
        detection = {"prc_name": run.prc_name, "prc_name_match": "exact"}

    else:
        detection = {"exe": run.exe, "exe_match": "exact"}

    return [
        {"id": "", "name": (run.app_name or run.prc_name or run.exe)[:160], "quotas": {}, "detections": [detection]},
    ]

class QuickLimitForm(forms.Form):
    """Restrict the submitted change to the selected run and one interval."""

    version = forms.CharField(max_length=64)
    interval = forms.CharField(required=False, max_length=19)
    application = forms.CharField(required=False, max_length=19)
    minutes = forms.IntegerField(min_value=1, max_value=2_147_483_647 // 60)
    detections = forms.JSONField()
    scope = forms.ChoiceField(choices=[("all", "all")], required=False)

    def __init__(self, *args: object, run: ApplicationRun, **kwargs: object) -> None:
        super().__init__(*args, **kwargs)
        self.run = run
        self.schedule = build_draft(run.account)

        if not run.account.schedule_id:
            self.schedule["intervals"] = [{
                "id": "", "since": "00:00", "till": "24:00", "weekdays": 127, "enabled": True,
                "quotas_enabled": True, "max_sessions": "", "max_duration": "", "break_duration": "0", "apps": [],
            }]

    @cached_property
    def draft(self) -> dict:
        """A missing schedule is distinct from an existing but suspended one."""
        schedule = self.schedule
        choices = [item for item in schedule["intervals"] if item["enabled"] and item["quotas_enabled"]]
        applications = find_applications(self.run, choices)
        # Schedule version covers all quotas. Translated hints are not part of the stored rules.
        state = [
            self.run.pk, schedule["version"], [(app["id"], app["name"], app["detections"]) for app in applications],
        ]
        return {
            "version": hashlib.sha256(json.dumps(state, sort_keys=True).encode()).hexdigest(),
            "recipient": describe_account(self.run.account),
            **{key: schedule[key] for key in ("mode", "schedule_name", "shared", "recipients")},
            "intervals": [
                {"id": item["id"], "label": describe_interval(item["weekdays"], item["since"], item["till"])}
                for item in choices
            ],
            "daily": len(choices) == 1 and choices[0]["weekdays"] == 127
            and choices[0]["since"] == "00:00" and choices[0]["till"] == "24:00",
            "applications": applications,
        }

    def save(self) -> None:
        """Rebuild the complete draft on the server; preserve existing launch limits."""
        data = self.cleaned_data
        draft = self.draft

        if data["version"] != draft["version"]:
            raise ValidationError(_("The rules changed. Reload the card before saving."), code="stale")

        application = next((app for app in draft["applications"] if app["id"] == data["application"]), None)

        if (
            not application or "application" not in self.data or "interval" not in self.data
            or not any(item["id"] == data["interval"] for item in draft["intervals"])
            or (draft["shared"] and data["scope"] != "all")
        ):
            raise ValidationError(_("Check the schedule and application limits."))

        if reason := application["quotas"].get(data["interval"], {}).get("reason"):
            raise ValidationError(reason)

        intervals = self.schedule["intervals"]

        for item in intervals:
            quota = next((app for app in item["apps"] if app["id"] == application["id"]), None)

            if item["id"] == data["interval"]:

                if not quota:
                    quota = {"id": application["id"], "name": application["name"], "max_launches": ""}
                    item["apps"].append(quota)

                quota.update(max_time=f"{data["minutes"]}", enabled=True)

            if quota:
                quota["detections"] = data["detections"]

        editor = AccountLimitsForm({
            "mode": "restrict", "version": self.schedule["version"], "scope": data["scope"],
            "intervals": json.dumps(intervals),
        }, account=self.run.account, selected_app=application["id"])

        if not editor.is_valid():
            raise ValidationError(_("Check the schedule and application limits."))

        editor.save()
