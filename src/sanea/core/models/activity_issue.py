"""Reported enforcement failures and notices of lost or restored accounting state."""

from typing import ClassVar

from django.db import models
from django.utils.translation import gettext_lazy as _

from .base import TimestampedModel


class ActivityIssue(TimestampedModel):
    """One immutable issue, independent of the lifetime of an application run."""

    account = models.ForeignKey("Account", on_delete=models.CASCADE, verbose_name=_("Account"))
    ident = models.UUIDField(_("Issue identifier"))
    kind = models.CharField(_("Type"), max_length=16)
    timestamp = models.PositiveBigIntegerField(_("Timestamp"), db_index=True)
    reason = models.CharField(_("Reason"), max_length=64)
    application_ident = models.PositiveBigIntegerField(_("Application identifier"), null=True)
    wnd_ident = models.PositiveBigIntegerField(_("Window identifier"), null=True)
    last_observed_at = models.PositiveBigIntegerField(_("Last observed"), null=True)

    class Meta:
        verbose_name = _("Activity issue")
        verbose_name_plural = _("Activity issues")
        constraints: ClassVar[list] = [
            models.UniqueConstraint(fields=("account", "ident"), name="activityissue_account_ident"),
        ]
