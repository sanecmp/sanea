"""Results shared by activity reports and views."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ApplicationUsage:
    """Aggregated launches and observed time for one application identity."""

    run_id: int
    prc_name: str
    exe: str
    duration: int | None
    launches: int
    last_used: int
    app_id: str | None = None
    app_name: str | None = None

    @property
    def name(self) -> str:
        """Prefer the application label without losing technical process fields."""
        return self.app_name or self.prc_name or self.exe

@dataclass(frozen=True, slots=True)
class UsageTimeline:
    """Observed time by person and application between explicit time boundaries."""

    boundaries: tuple[int, ...]
    people: dict[int | None, tuple[int, ...]]
    account_seconds: dict[int, int]
    account_applications: dict[int, tuple[ApplicationUsage, ...]]

    @property
    def screen_time(self) -> int:
        """Count each observed session segment once, independently of application use."""
        return sum(sum(durations) for durations in self.people.values())

@dataclass(frozen=True, slots=True)
class ActivityReport:
    """Complete activity data required by the overview interface."""

    timeline: UsageTimeline
    session_count: int
