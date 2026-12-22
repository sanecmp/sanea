"""Editable weekly schedules shared by local accounts."""

from typing import ClassVar

from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import F, Q
from django.utils.translation import gettext_lazy as _
from sanelib.protocol.schedule import AppLimit as ClientAppLimit
from sanelib.protocol.schedule import Interval as ClientInterval
from sanelib.protocol.schedule import Schedule as ClientSchedule

from .base import TimestampedModel
from .validation import NON_NEGATIVE


class Schedule(TimestampedModel):
    """A weekly schedule whose accounts keep independent usage counters."""

    name = models.CharField(verbose_name=_("Name"), max_length=160)

    class Meta:
        verbose_name = _("Schedule")
        verbose_name_plural = _("Schedules")
        ordering = ("name", "pk")

    def __str__(self) -> str:
        return self.name

    def build_client_config(self) -> ClientSchedule:
        """Publish only intervals that permit access."""
        return ClientSchedule(
            ident=self.pk,
            intervals=tuple(interval.build_client_config() for interval in self.intervals.all() if interval.enabled),
        )

class Interval(TimestampedModel):
    """One allowed time range shared by all weekdays in the mask."""

    schedule = models.ForeignKey(
        Schedule, verbose_name=_("Schedule"), on_delete=models.CASCADE, related_name="intervals",
    )
    weekdays = models.PositiveSmallIntegerField(
        verbose_name=_("Weekdays"),
        validators=[MinValueValidator(1), MaxValueValidator(127)],
        help_text=_("Weekday mask with Monday in the lowest bit and Sunday in the seventh bit."),
    )
    since = models.PositiveSmallIntegerField(
        verbose_name=_("Start minute"), validators=[NON_NEGATIVE, MaxValueValidator(1_439)],
    )
    till = models.PositiveSmallIntegerField(
        verbose_name=_("End minute"), validators=[MinValueValidator(1), MaxValueValidator(1_440)],
    )
    enabled = models.BooleanField(verbose_name=_("Include in schedule"), default=True)
    quotas_enabled = models.BooleanField(
        verbose_name=_("Apply limits"), default=True,
        help_text=_("When disabled, allow access during this interval without session or application limits."),
    )
    max_sessions = models.PositiveIntegerField(
        verbose_name=_("Maximum sessions"), null=True, blank=True, validators=[NON_NEGATIVE],
    )
    max_duration = models.PositiveIntegerField(
        verbose_name=_("Maximum duration"), null=True, blank=True, validators=[NON_NEGATIVE],
        help_text=_("Maximum duration of one session in seconds; empty means unlimited."),
    )
    break_duration = models.PositiveIntegerField(
        verbose_name=_("Break duration"), default=0, validators=[NON_NEGATIVE],
        help_text=_("Required break duration in seconds; zero disables the break."),
    )

    class Meta:
        verbose_name = _("Interval")
        verbose_name_plural = _("Intervals")
        ordering = ("schedule_id", "weekdays", "since", "pk")
        constraints: ClassVar[list] = [
            models.CheckConstraint(
                condition=Q(weekdays__gte=1, weekdays__lte=127),
                name="core_interval_weekdays_valid",
            ),
            models.CheckConstraint(
                condition=Q(since__gte=0, since__lt=F("till"), till__lte=1_440),
                name="core_interval_bounds_valid",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.weekdays}:{self.since}-{self.till}"

    def clean(self) -> None:
        """Reject enabled intervals that overlap on at least one weekday."""
        super().clean()

        if not self.enabled or not self.schedule_id:
            return

        # Django also calls clean() after field validation fails. Do not send
        # invalid masks or minute values to SQLite as query parameters.

        if not all(isinstance(value, int) for value in (self.weekdays, self.since, self.till)):
            return

        if not 1 <= self.weekdays <= 127 or not 0 <= self.since < self.till <= 1_440:
            return

        overlaps = type(self).objects.alias(shared_days=F("weekdays").bitand(self.weekdays)).filter(
            schedule_id=self.schedule_id,
            enabled=True,
            shared_days__gt=0,
            since__lt=self.till,
            till__gt=self.since,
        )

        if overlaps.exclude(pk=self.pk).exists():
            raise ValidationError({"since": _("Enabled intervals must not overlap.")})

    def build_client_config(self) -> ClientInterval:
        """Keep the allowed interval even when its quotas are turned off."""
        apps = ()

        if self.quotas_enabled:
            apps = tuple(limit.build_client_config() for limit in self.apps.all() if limit.enabled)

        return ClientInterval(
            ident=self.pk,
            weekdays=tuple(day for day in range(7) if self.weekdays & (1 << day)),
            since=self.since,
            till=self.till,
            max_sessions=self.max_sessions if self.quotas_enabled else None,
            max_duration=self.max_duration if self.quotas_enabled else None,
            break_duration=self.break_duration if self.quotas_enabled else 0,
            apps=apps,
        )

class AppLimit(TimestampedModel):
    """One application's time and launch budget within an interval."""

    interval = models.ForeignKey(
        Interval, verbose_name=_("Interval"), on_delete=models.CASCADE, related_name="apps",
    )
    application = models.ForeignKey(
        "Application", verbose_name=_("Application"), on_delete=models.PROTECT, related_name="limits",
    )
    enabled = models.BooleanField(verbose_name=_("Apply limits"), default=True)
    max_time = models.PositiveIntegerField(
        verbose_name=_("Maximum time"), null=True, blank=True, validators=[NON_NEGATIVE],
        help_text=_("Maximum total usage time in seconds; empty means unlimited."),
    )
    max_launches = models.PositiveIntegerField(
        verbose_name=_("Maximum launches"), null=True, blank=True, validators=[NON_NEGATIVE],
    )

    class Meta:
        verbose_name = _("Application limit")
        verbose_name_plural = _("Application limits")
        ordering = ("interval_id", "application_id")
        constraints: ClassVar[list] = [
            models.UniqueConstraint(
                fields=("interval", "application"),
                name="core_app_limit_interval_application_unique",
            ),
            models.CheckConstraint(
                condition=Q(max_time__isnull=False) | Q(max_launches__isnull=False),
                name="core_app_limit_has_quota",
                violation_error_message=_("Set at least one of maximum launches or maximum time."),
            ),
        ]

    def __str__(self) -> str:
        return f"{self.interval_id}:{self.application_id}"

    def build_client_config(self) -> ClientAppLimit:
        """Refer to the shared application without duplicating its detection rules."""
        return ClientAppLimit(application=self.application_id, max_time=self.max_time, max_launches=self.max_launches)
