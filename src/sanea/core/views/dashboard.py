"""Parent dashboard with a shared activity report."""

from collections.abc import Callable
from datetime import datetime, time, timedelta
from itertools import pairwise

from django.db import transaction
from django.db.models import QuerySet
from django.http import HttpRequest, HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.translation import gettext_lazy as _
from django.views.decorators.http import require_GET

from ...utils.applications import is_desktop_component
from ...utils.schedule import format_clock
from ..forms import ActivityFilterForm
from ..forms.quick_limit import describe_days, describe_interval, matches_run
from ..models import Account, AccountMode, ActivityReport, ActivitySession, AppLimit, ApplicationRun, Computer
from ..services.activity_report import activity_freshness, build_activity_report
from ..services.activity_timeline import application_duration, iter_run_windows
from .access import management_required
from .base import ManagedView

_CHART_COLORS = ("#128678", "#f3ac4e", "#7871c6", "#4c96cc", "#de7366", "#658347")

class _ActivityPresenter:
    """Prepare activity reports for the selected accounts and period."""

    def __init__(self, request: HttpRequest) -> None:
        self.request = request

    def build_context(self) -> dict[str, object]:
        """Build the complete dashboard context."""
        return {
            "page_title": _("Activity"),
            **self.build_activity_context(),
        }

    def build_activity_context(self) -> dict[str, object]:
        """Validate activity filters and prepare report presentation data."""
        request = self.request
        data = request.GET.copy()
        data.setdefault("period", ActivityFilterForm.PERIOD_TODAY)
        form = ActivityFilterForm(data)
        context: dict[str, object] = {
            "activity_filter": form,
            "activity_url": reverse("core:dashboard"),
            "activity_report": None,
        }

        valid = form.is_valid()
        context["activity_period"] = form.cleaned_data.get("period", form.PERIOD_INITIAL)

        if not valid:
            return context

        today = timezone.localdate()
        since, till = form.get_date_range(today)
        accounts = form.get_accounts()
        hourly = till - since == timedelta(days=1)

        with transaction.atomic():
            report = build_activity_report(accounts, since, till)
            freshness = activity_freshness(accounts)
            chart = self.build_chart(accounts, report, hourly=hourly)
            has_accounts = bool(chart["datasets"])
            has_computers = has_accounts or Computer.objects.exists()
            cards = self.build_cards(accounts, report)

        context.update(
            {
                "activity_report": report,
                "cards": cards,
                "hourly": hourly,
                "activity_has_accounts": has_accounts,
                "activity_has_computers": has_computers,
                "activity_granularity": _("Screen time by hour") if hourly else _("Screen time by day"),
                "activity_series": [
                    {"label": row["label"], "duration": sum(row["data"]), "color": row["backgroundColor"]}
                    for row in chart["datasets"]
                ],
                **freshness,
                "activity_since": since,
                "activity_till": till - timedelta(days=1),
                "activity_timezone": timezone.get_current_timezone_name(),
                "activity_chart": chart,
                "activity_screen_time": report.timeline.screen_time,
            }
        )
        return context

    @staticmethod
    def build_cards(accounts: QuerySet[Account], report: ActivityReport) -> list[dict[str, object]]:
        """Route each limit action to its own account, even for shared computers."""
        timeline = report.timeline
        quotas = AppLimit.objects.filter(
            enabled=True, interval__enabled=True, interval__quotas_enabled=True,
            interval__schedule_id__in=accounts.filter(mode=AccountMode.RESTRICT).values("schedule_id"),
        ).select_related("interval", "application").prefetch_related("application__detections")
        by_schedule: dict[int, list[AppLimit]] = {}

        for quota in quotas:
            by_schedule.setdefault(quota.interval.schedule_id, []).append(quota)

        cards = []

        for account in accounts.select_related("person", "computer").order_by(
            "person__name", "computer__name", "login",
        ):
            rows = []

            for app in timeline.account_applications.get(account.pk, ()):
                matched = [
                    quota for quota in by_schedule.get(account.schedule_id, ())
                    if account.mode == AccountMode.RESTRICT
                    and any(matches_run(rule, app) for rule in quota.application.detections.all())
                ]
                limits = []

                for quota in matched:
                    interval = quota.interval
                    label = (
                        describe_interval(interval.weekdays, format_clock(interval.since), format_clock(interval.till))
                        if len(matched) > 1 else describe_days(interval.weekdays)
                    )
                    limits.append((label, quota))

                rows.append({"app": app, "limits": limits})

            cards.append({"account": account, "seconds": timeline.account_seconds.get(account.pk, 0), "rows": rows})

        cards.sort(key=lambda card: not (card["seconds"] or card["rows"]))
        return cards

    @staticmethod
    def build_chart(accounts: QuerySet[Account], report: ActivityReport, *, hourly: bool) -> dict[str, object]:
        """Build stacked bars and identify repeated local times by their UTC offset."""
        zone = timezone.get_current_timezone()
        timeline = report.timeline
        moments = [datetime.fromtimestamp(timestamp, zone) for timestamp in timeline.boundaries]
        show_offset = moments[0].utcoffset() != moments[-1].utcoffset()
        moment_format = "%d.%m.%Y %H:%M %z" if show_offset else "%d.%m.%Y %H:%M"
        labels = [date_format(moment, "H:i" if hourly else "d.m") for moment in moments[:-1]]
        people = {
            account.person_id: account.person.name
            if account.person_id
            else _("No user")
            for account in accounts.select_related("person")
        }

        datasets = []

        for index, (person_id, label) in enumerate(
            sorted(people.items(), key=lambda item: f"{item[1]}")
        ):
            color = _CHART_COLORS[index % len(_CHART_COLORS)]
            datasets.append(
                {
                    "label": f"{label}",
                    "data": timeline.people.get(person_id, (0,) * len(labels)),
                    "backgroundColor": color,
                }
            )

        return {
            "labels": labels,
            "ticks": labels if hourly else [
                date_format(moment, "D" if len(labels) == 7 else "j") for moment in moments[:-1]
            ],
            "tooltipTitles": [
                f"{lower:{moment_format}} — {upper:{moment_format}}" for lower, upper in pairwise(moments)
            ],
            "datasets": datasets,
            "units": {"hour": _("h"), "minute": _("min"), "second": _("sec")},
        }

class DashboardView(ManagedView):
    """Render activity statistics with progressively enhanced filters."""

    def get_ajax_handlers(self) -> dict[str, Callable[..., HttpResponse]]:
        """Return the independently refreshable activity handler."""
        return {
            "method:GET activity-filter": self.render_activity,
            "method:GET activity-option-*": self.render_activity,
            "method:GET activity-usage": self.render_usage,
        }

    def dispatch(self, request: HttpRequest, **kwargs: object) -> HttpResponse:
        """Render the complete dashboard."""
        context = _ActivityPresenter(request).build_context()
        return render(request, "sanea/dashboard.html", context)

    def render_activity(self, request: HttpRequest, **kwargs: object) -> HttpResponse:
        """Render filtered activity without replacing page navigation."""
        context = _ActivityPresenter(request).build_activity_context()
        return render(request, "sanea/dashboard/_activity.html", context)

    def render_usage(self, request: HttpRequest, **kwargs: object) -> HttpResponse:
        """Refresh activity while keeping the current filter controls intact."""
        context = _ActivityPresenter(request).build_activity_context()
        return render(request, "sanea/dashboard/_usage.html", context)

dashboard = DashboardView().as_view()

@management_required
@require_GET
@transaction.atomic
def activity_details(request: HttpRequest, account_pk: int, run_pk: int | None = None) -> HttpResponse:
    """Load only the selected account or application's observations on demand."""
    form = ActivityFilterForm(request.GET)

    if not form.is_valid():
        return HttpResponseBadRequest()

    account = get_object_or_404(form.get_accounts().select_related("person", "computer"), pk=account_pk)
    since, till = form.get_date_range(timezone.localdate())
    zone = timezone.get_current_timezone()
    lower, upper = (int(datetime.combine(day, time.min, zone).timestamp()) for day in (since, till))
    application = None
    overlap = False

    if run_pk is None:
        sessions = ActivitySession.objects.filter(account=account).order_by("-started", "-pk")
        windows = list(iter_run_windows(sessions, lower, upper))
        duration = sum(window.duration or 0 for window in windows)

    else:
        runs = ApplicationRun.objects.filter(account=account)
        application = get_object_or_404(runs, pk=run_pk)
        runs = runs.filter(app_id=application.app_id)

        if not application.app_id:
            runs = runs.filter(prc_name=application.prc_name, exe=application.exe)

        windows = [
            window for window in iter_run_windows(runs.order_by("-started", "-pk"), lower, upper)
            if not is_desktop_component(window.run.prc_name, window.run.exe, window.run.app_id)
        ]
        duration = application_duration(windows)
        overlap = sum(window.duration or 0 for window in windows) > (duration or 0)

    return render(request, "sanea/dashboard/_details.html", {
        "account": account, "application": application, "windows": windows, "duration": duration,
        "overlap": overlap, "zone": timezone.get_current_timezone_name(),
        "since": since, "until": till - timedelta(days=1),
    })
