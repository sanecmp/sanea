"""Activity report presentation filters."""

from datetime import datetime

from django import template
from django.utils import timezone
from django.utils.translation import gettext as _

register = template.Library()

@register.filter
def activity_duration(value: int | None) -> str:
    """Format seconds as a compact duration, or a dash when still unknown."""

    if value is None:
        return "—"

    seconds_total = max(value, 0)
    hours, remainder = divmod(seconds_total, 3_600)
    minutes, seconds = divmod(remainder, 60)

    if hours:
        return f"{hours}:{minutes:02d}:{seconds:02d}"

    return f"{minutes}:{seconds:02d}"

@register.filter
def activity_datetime(value: int | None) -> datetime | None:
    """Convert a Unix timestamp to the current sanea timezone."""

    if value is None:
        return None

    return timezone.datetime.fromtimestamp(value, timezone.get_current_timezone())

@register.filter
def short_duration(value: int) -> str:
    """Display whole hours and minutes, keeping sub-minute activity visible."""
    hours, seconds = divmod(value, 3_600)
    minutes = seconds // 60

    if hours:
        return f"{hours} {_("h")} {minutes} {_("min")}"

    if 0 < value < 60:
        return f"{value} {_("sec")}"

    return f"{minutes} {_("min")}"
