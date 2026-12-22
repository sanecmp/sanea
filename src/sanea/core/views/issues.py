"""Accounting and enforcement issues scoped to one computer."""

from datetime import datetime

from django.http import HttpRequest
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from ...utils.periods import ReportingPeriod
from ..forms import IssueFilterForm
from ..models import ActivityIssue, Application, Computer

_ISSUE_LIMIT = 100

class IssuePanel:
    """Build the issue history shown inside a computer log."""

    def __init__(self, request: HttpRequest) -> None:
        self.request = request

    def build_context(self, computer: Computer) -> dict[str, object]:
        """Filter reported failures independently of the most recent log snapshot."""
        data = self.request.GET.copy()
        data.setdefault("issues-period", ReportingPeriod.DAYS_7)
        form = IssueFilterForm(data, prefix="issues")
        context = {"issue_filter": form, "issue_limit": _ISSUE_LIMIT}

        if not form.is_valid():
            return context

        since, till = form.get_timestamp_range(timezone.now())
        failures = ActivityIssue.objects.filter(account__computer=computer).select_related("account__person")

        if since is not None:
            failures = failures.filter(timestamp__gte=since)

        if till is not None:
            failures = failures.filter(timestamp__lt=till)

        rows = list(failures.order_by("-timestamp", "-pk")[:_ISSUE_LIMIT + 1])
        return {
            **context,
            "issue_rows": self.build_issue_rows(rows[:_ISSUE_LIMIT]),
            "issues_truncated": len(rows) > _ISSUE_LIMIT,
        }

    @classmethod
    def build_issue_rows(cls, failures: list[ActivityIssue]) -> tuple[dict[str, object], ...]:
        """Convert stored failures to rows in sanea's current timezone."""
        identifiers = {item.application_ident for item in failures if item.application_ident is not None}
        applications = dict(Application.objects.filter(pk__in=identifiers).values_list("pk", "name"))
        rows = []
        add_row = rows.append

        for failure in failures:
            account = failure.account
            add_row(
                {
                    "account": account,
                    "application": applications.get(failure.application_ident),
                    "timestamp": datetime.fromtimestamp(
                        failure.timestamp,
                        timezone.get_current_timezone(),
                    ),
                    "reason": cls.format_reason(failure.reason),
                    "last_observed": datetime.fromtimestamp(failure.last_observed_at, timezone.get_current_timezone())
                    if failure.last_observed_at is not None else None,
                }
            )

        return tuple(rows)

    @staticmethod
    def format_reason(reason: str | None) -> str:
        """Format a protocol reason for display without hiding its meaning."""

        if not reason:
            unknown_reason = _("Unknown reason")
            return f"{unknown_reason}"

        notices = {
            "close_unsupported": _("This window does not support automatic closing."),
            "close_failed": _("The application window could not be closed."),
            "close_timeout": _("The application did not close its window in time."),
            "window_unavailable": _("Application limit reached. No window is available to close."),
            "restored": _("Restored from backup. Some usage and quota data may be missing."),
            "reset": _("Accounting restarted without a backup. Previous quota usage may be missing."),
            "conflict": _("Activity could not be reconciled with the computer."),
            "corrupt": _("The computer isolated a damaged activity record."),
            "oversize": _("The computer could not send an oversized activity record."),
        }

        if reason in notices:
            return f"{notices[reason]}"

        return reason.replace("_", " ").capitalize()
