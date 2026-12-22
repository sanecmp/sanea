"""Bounded recognition choices from explicitly scoped activity."""

from dataclasses import dataclass

from django.db.models import Max, QuerySet
from django.db.models.functions import Length

from ..models import ApplicationRun, DetectionRule


@dataclass(frozen=True, slots=True)
class RecognitionSuggestion:
    """A recognition value with an optional application name for display."""

    value: str
    name: str
    process: str

def get_activity_suggestions(events: QuerySet[ApplicationRun]) -> tuple[RecognitionSuggestion, ...]:
    """Read at most 50 recent application IDs in one query, retaining the newest label."""
    fields = ("app_id", "app_name", "prc_name")
    max_length = DetectionRule._meta.get_field("app_id").max_length
    values = (
        events.annotate(value_length=Length("app_id"))
        .filter(value_length__gt=0, value_length__lte=max_length)
        .values(*fields)
        .annotate(last_used=Max("started"))
        .order_by("-last_used", *fields)
        .values_list(*fields)[:50]
    )
    unique: dict[str, RecognitionSuggestion] = {}

    for value, name, process in values:

        if value.strip():
            # The newest name wins; renaming must not duplicate an ID in the list.
            unique.setdefault(value, RecognitionSuggestion(value, name or "", process))

    return tuple(unique.values())
