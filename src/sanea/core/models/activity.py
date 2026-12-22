"""One authoritative snapshot per observed session or application run."""

from typing import ClassVar

from django.db import models
from django.utils.translation import gettext_lazy as _

from .base import TimestampedModel


class ActivityRun(TimestampedModel):
    """Bounds of the run itself; only its segments contribute usage."""

    account = models.ForeignKey("Account", on_delete=models.CASCADE, verbose_name=_("Account"))
    ident = models.UUIDField(_("Run identifier"))
    revision = models.PositiveBigIntegerField(_("Revision"))
    digest = models.CharField(_("Snapshot digest"), max_length=64)
    started = models.PositiveBigIntegerField(_("Started"))
    observed_at = models.PositiveBigIntegerField(_("Last observed"))
    finished = models.PositiveBigIntegerField(_("Finished"), null=True)
    actor = models.CharField(_("Actor"), max_length=16, null=True)

    class Meta:
        abstract = True
        constraints: ClassVar[list] = [
            models.UniqueConstraint(fields=("account", "ident"), name="%(class)s_account_ident"),
            models.CheckConstraint(condition=models.Q(revision__gt=0), name="%(class)s_positive_revision"),
        ]
        indexes: ClassVar[list] = [
            models.Index(fields=("account", "started"), name="%(class)s_start"),
            models.Index(fields=("account", "finished"), name="%(class)s_end"),
        ]

    def __str__(self) -> str:
        return f"{self.ident} ({self.account_id})"

class ActivitySession(ActivityRun):
    """A login session, including time first observed after login."""

    sess_ident = models.TextField(_("Session identifier"))

    class Meta(ActivityRun.Meta):
        verbose_name = _("Login session")
        verbose_name_plural = _("Login sessions")

class ApplicationRun(ActivityRun):
    """The session UUID can arrive before its session or be unknown."""

    session_ident = models.UUIDField(_("Session identifier"), null=True)
    prc_name = models.TextField(_("Process name"))
    exe = models.TextField(_("Executable"))
    observed_via = models.CharField(_("Observation source"), max_length=16)
    app_id = models.CharField(_("Application identifier"), max_length=4096, null=True)
    app_name = models.CharField(_("Application name"), max_length=512, null=True)

    class Meta(ActivityRun.Meta):
        verbose_name = _("Application run")
        verbose_name_plural = _("Application runs")

    def get_application_key(self) -> tuple[str, ...]:
        """Keep distinct semantic identities even when their labels match."""
        return (self.app_id,) if self.app_id else (self.prc_name, self.exe)

class UsageSegment(models.Model):
    """An observed half-open interval. Clock corrections can repeat a pair."""

    started = models.PositiveBigIntegerField(_("Started"))
    ended = models.PositiveBigIntegerField(_("Finished"), db_index=True)
    extendable = models.BooleanField(_("Open segment"), default=False)

    class Meta:
        abstract = True
        constraints: ClassVar[list] = [
            models.CheckConstraint(condition=models.Q(ended__gt=models.F("started")), name="%(class)s_positive_length"),
        ]
        indexes: ClassVar[list] = [models.Index(fields=("run", "ended"), name="%(class)s_run_end")]

class SessionSegment(UsageSegment):
    """Observed time for one session."""

    run = models.ForeignKey(ActivitySession, on_delete=models.CASCADE, related_name="segments", db_index=False)

    class Meta(UsageSegment.Meta):
        verbose_name = _("Session segment")
        verbose_name_plural = _("Session segments")

class ApplicationSegment(UsageSegment):
    """Observed time for one application run."""

    run = models.ForeignKey(ApplicationRun, on_delete=models.CASCADE, related_name="segments", db_index=False)

    class Meta(UsageSegment.Meta):
        verbose_name = _("Application segment")
        verbose_name_plural = _("Application segments")
