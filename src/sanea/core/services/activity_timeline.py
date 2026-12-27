"""Usage within an exact time window, based on observed activity."""

import itertools
from bisect import bisect_right
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass
from uuid import UUID

from django.db import transaction
from django.db.models import Prefetch, Q, QuerySet

from ...utils.applications import is_desktop_component
from ..models import (
    Account, ActivitySession, ApplicationRun, ApplicationSegment, ApplicationUsage, SessionSegment, UsageTimeline,
)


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

@dataclass(frozen=True, slots=True)
class RunWindow[Run: (ActivitySession, ApplicationRun)]:
    """One run with only its observed intervals inside the selected period."""

    run: Run
    intervals: tuple[tuple[int, int], ...]

    @property
    def has_separate_intervals(self) -> bool:
        """Show observed intervals when the run bounds alone cannot explain its duration."""
        return bool(self.intervals) and self.intervals != ((self.run.started, self.run.finished),)

    @property
    def duration(self) -> int | None:
        """Distinguish a new, unmeasured launch from a completed short one."""

        if not self.intervals and self.run.finished is None:
            return None

        return sum(end - start for start, end in self.intervals)

def iter_run_windows[Run: (ActivitySession, ApplicationRun)](
    runs: QuerySet[Run], since: int, till: int,
) -> Iterator[RunWindow[Run]]:
    """Include new launches and runs carried into the period, without counting gaps."""
    model = SessionSegment if runs.model is ActivitySession else ApplicationSegment
    segments = model.objects.filter(started__lt=till, ended__gt=since)
    selected = runs.filter(
        Q(started__gte=since, started__lt=till) | Q(pk__in=segments.values("run_id"))
    ).prefetch_related(Prefetch("segments", queryset=segments.order_by("pk"), to_attr="observations"))

    for run in selected.iterator(chunk_size=500):
        yield RunWindow(run, tuple(
            (max(segment.started, since), min(segment.ended, till)) for segment in run.observations
        ))

def _session_app_seconds(windows: list[RunWindow[ApplicationRun]]) -> int:
    """Count concurrent runs once, retaining repeated time within a run after clock rollback."""

    if len(windows) == 1:
        return windows[0].duration or 0

    events = []

    for window in windows:

        for start, end in window.intervals:
            events.append((start, window.run.pk, 1))
            events.append((end, window.run.pk, -1))

    # Each level counts runs covering at least that many passes through the same second.
    active: dict[int, int] = defaultdict(int)
    levels: dict[int, int] = defaultdict(int)
    previous = seconds = 0

    for timestamp, run_id, change in sorted(events):
        seconds += (timestamp - previous) * len(levels)
        previous = timestamp
        level = active[run_id] + 1 if change > 0 else active[run_id]
        active[run_id] += change
        levels[level] += change

        if not levels[level]:
            del levels[level]

    return seconds

def application_duration(windows: list[RunWindow[ApplicationRun]]) -> int | None:
    """Merge only launches known to belong to the same login session."""
    sessions: dict[UUID | int, list[RunWindow[ApplicationRun]]] = defaultdict(list)

    for window in windows:

        if window.intervals or window.run.finished is not None:
            sessions[window.run.session_ident or window.run.pk].append(window)

    if not sessions:
        return None

    return sum(_session_app_seconds(group) for group in sessions.values())

def collect_applications(
    accounts: QuerySet[Account], since: int, till: int,
) -> dict[int, tuple[ApplicationUsage, ...]]:
    """Count launches by start time independently of observed usage."""
    runs = ApplicationRun.objects.filter(account__in=accounts)
    totals: dict[tuple[int, tuple[str, ...]], list[RunWindow[ApplicationRun]]] = defaultdict(list)

    for window in iter_run_windows(runs, since, till):
        run = window.run

        if not is_desktop_component(run.prc_name, run.exe, run.app_id):
            totals[run.account_id, run.get_application_key()].append(window)

    groups: dict[int, list[ApplicationUsage]] = defaultdict(list)

    for windows in totals.values():
        run = max((window.run for window in windows), key=lambda item: (item.started, item.pk))
        last_used = max(
            max((end for start, end in window.intervals), default=window.run.started) for window in windows
        )
        groups[run.account_id].append(ApplicationUsage(
            run_id=run.pk, prc_name=run.prc_name, exe=run.exe, app_id=run.app_id, app_name=run.app_name,
            duration=application_duration(windows),
            launches=sum(since <= window.run.started < till for window in windows),
            last_used=min(last_used, till - 1),
        ))

    return {
        account_id: tuple(
            sorted(items, key=lambda item: (-(item.duration or 0), -item.launches, item.prc_name, item.exe)),
        )
        for account_id, items in groups.items()
    }
