"""Usage within an exact time window, based on observed activity."""

import itertools
from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass

from django.db import transaction
from django.db.models import QuerySet

from ...utils.applications import is_desktop_component
from ..models import Account, ApplicationRun, ApplicationSegment, ApplicationUsage, SessionSegment, UsageTimeline


@transaction.atomic
def build_usage_timeline(
    accounts: QuerySet[Account], since: int, till: int, *, bucket_seconds: int = 3_600,
    bucket_boundaries: tuple[int, ...] | None = None,
) -> UsageTimeline:
    """Sum recorded usage intervals intersecting ``[since, till)``.

    Concurrent accounts and applications retain their separately recorded time.
    Explicit ``bucket_boundaries`` support local calendar days of varying lengths.
    Their first interval must contain ``since`` and the last boundary must be
    ``till``. Otherwise, use uniform intervals of ``bucket_seconds``.
    """

    if since < 0 or till <= since:
        raise ValueError("require 0 <= since < till")

    if bucket_seconds <= 0:
        raise ValueError("bucket_seconds must be positive")

    if bucket_boundaries is None:
        bucket_boundaries = (*range(since, till, bucket_seconds), till)

    if (
        len(bucket_boundaries) < 2
        or not (bucket_boundaries[0] <= since < bucket_boundaries[1])
        or bucket_boundaries[-1] != till
        or any(lower >= upper for lower, upper in itertools.pairwise(bucket_boundaries))
    ):
        raise ValueError("bucket boundaries must increase, contain since in the first interval and end at till")

    people, seconds = collect_sessions(accounts, since, till, bucket_boundaries)
    return UsageTimeline(
        boundaries=bucket_boundaries,
        people=people, account_seconds=seconds,
        account_applications=collect_applications(accounts, since, till),
    )

def collect_sessions(
    accounts: QuerySet[Account], since: int, till: int, boundaries: tuple[int, ...],
) -> tuple[dict[int | None, tuple[int, ...]], dict[int, int]]:
    """Clip observed session time, then split it across local boundaries."""
    people: dict[int | None, list[int]] = defaultdict(lambda: [0] * (len(boundaries) - 1))
    seconds: dict[int, int] = defaultdict(int)
    segments = SessionSegment.objects.filter(
        run__account__in=accounts, started__lt=till, ended__gt=since,
    ).values_list("started", "ended", "run__account_id", "run__account__person_id")

    for started, ended, account_id, person_id in segments.iterator():
        lower = max(started, since)
        upper = min(ended, till)
        seconds[account_id] += upper - lower
        index = bisect_right(boundaries, lower) - 1
        usage = people[person_id]

        while lower < upper:
            bucket_end = min(boundaries[index + 1], upper)
            usage[index] += bucket_end - lower
            lower = bucket_end
            index += 1

    return {person_id: tuple(durations) for person_id, durations in people.items()}, dict(seconds)

@dataclass(slots=True)
class _ApplicationTotals:
    run: ApplicationRun
    duration: int | None = None
    launches: int = 0
    last_used: int = 0

def collect_applications(
    accounts: QuerySet[Account], since: int, till: int,
) -> dict[int, tuple[ApplicationUsage, ...]]:
    """Count launches by start time independently of observed usage."""
    runs = ApplicationRun.objects.filter(account__in=accounts)
    observed: dict[int, tuple[int, int]] = {}
    segments = ApplicationSegment.objects.filter(
        run__account__in=accounts, started__lt=till, ended__gt=since,
    ).values_list("run_id", "started", "ended")

    for run_id, started, ended in segments.iterator():
        duration, last_used = observed.get(run_id, (0, 0))
        duration += min(ended, till) - max(started, since)
        observed[run_id] = duration, max(last_used, min(ended, till - 1))

    fields = ("account_id", "started", "finished", "prc_name", "exe", "app_id", "app_name")
    starts = runs.filter(started__gte=since, started__lt=till).only(*fields)
    totals: dict[tuple[int, tuple[str, ...]], _ApplicationTotals] = {}

    def add(run: ApplicationRun, *, launched: bool) -> None:
        duration, last_used = observed.pop(run.pk, (0, run.started))

        if is_desktop_component(run.prc_name, run.exe, run.app_id):
            return

        key = (run.account_id, run.get_application_key())
        total = totals.get(key)

        if total is None:
            total = totals[key] = _ApplicationTotals(run)

        elif (run.started, run.pk) > (total.run.started, total.run.pk):
            total.run = run

        if launched:
            total.launches += 1

        if duration or run.finished is not None:
            total.duration = (total.duration or 0) + duration

        total.last_used = max(total.last_used, last_used)

    for run in starts.iterator():
        add(run, launched=True)

    for run in runs.only(*fields).in_bulk(observed).values():
        add(run, launched=False)

    groups: dict[int, list[ApplicationUsage]] = defaultdict(list)

    for total in totals.values():
        run = total.run
        groups[run.account_id].append(ApplicationUsage(
            run_id=run.pk, prc_name=run.prc_name, exe=run.exe, app_id=run.app_id, app_name=run.app_name,
            duration=total.duration, launches=total.launches, last_used=total.last_used,
        ))

    return {
        account_id: tuple(
            sorted(items, key=lambda item: (-(item.duration or 0), -item.launches, item.prc_name, item.exe)),
        )
        for account_id, items in groups.items()
    }
