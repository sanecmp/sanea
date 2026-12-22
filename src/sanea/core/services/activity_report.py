"""Activity by local calendar day, for the selected accounts."""

from datetime import date, datetime, time, timedelta

from django.db import transaction
from django.db.models import Max, QuerySet
from django.utils import timezone

from ..models import Account, ActivityReport, ActivitySession, ApplicationRun
from .activity_timeline import build_usage_timeline


@transaction.atomic
def build_activity_report(
    accounts: QuerySet[Account], since: date, till: date,
) -> ActivityReport:
    """Read totals and hourly or daily series from one consistent snapshot."""

    if till <= since:
        raise ValueError("till must be later than since")

    boundaries = _get_boundaries(since, till)
    lower, upper = boundaries[0], boundaries[-1]
    timeline = build_usage_timeline(accounts, lower, upper, bucket_boundaries=boundaries)
    sessions = ActivitySession.objects.filter(account__in=accounts, started__gte=lower, started__lt=upper).count()
    return ActivityReport(timeline=timeline, session_count=sessions)

def _get_boundaries(since: date, till: date) -> tuple[int, ...]:
    """Split one local day into hours, keeping repeated hours distinct across DST."""
    zone = timezone.get_current_timezone()
    days = (till - since).days
    midnights = tuple(
        int(datetime.combine(since + timedelta(days=index), time.min, zone).timestamp())
        for index in range(days + 1)
    )

    if days > 1:
        return midnights

    lower, upper = midnights
    boundaries = [lower]

    while lower < upper:
        # A half-hour DST change can move the clock off the hour.
        local = datetime.fromtimestamp(lower, zone)
        lower = min(upper, lower + 3_600 - local.minute * 60 - local.second)
        boundaries.append(lower)

    return tuple(boundaries)

def activity_freshness(accounts: QuerySet[Account]) -> dict[str, datetime | None]:
    """A delayed upload does not imply a more recent observation."""
    timestamps = [
        model.objects.filter(account__in=accounts).aggregate(observed=Max("observed_at"), received=Max("updated"))
        for model in (ActivitySession, ApplicationRun)
    ]
    observed = max((item["observed"] for item in timestamps if item["observed"] is not None), default=None)
    return {
        "activity_last_observed": (
            datetime.fromtimestamp(observed, timezone.get_current_timezone()) if observed is not None else None
        ),
        "activity_last_received": max(
            (item["received"] for item in timestamps if item["received"] is not None), default=None,
        ),
    }
