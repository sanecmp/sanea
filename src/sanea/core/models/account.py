"""Local operating-system account model."""

from typing import ClassVar

from django.core.exceptions import ValidationError
from django.db import models
from django.utils.translation import gettext_lazy as _
from sanelib.protocol import Account as ClientAccount
from sanelib.protocol import Mode

from .base import TimestampedModel
from .choices import AccountMode
from .person import Person
from .validation import NON_NEGATIVE


class Account(TimestampedModel):
    """A local account identified by UID on one computer."""

    computer = models.ForeignKey(
        "Computer",
        verbose_name=_("Computer"),
        on_delete=models.CASCADE,
        related_name="accounts",
        help_text=_("Computer on which this local account exists."),
    )
    uid = models.PositiveBigIntegerField(
        verbose_name=_("UID"),
        validators=[NON_NEGATIVE],
        help_text=_("Local account UID used by logind and process accounting."),
    )
    login = models.CharField(
        verbose_name=_("Login"),
        max_length=256,
        help_text=_("Login most recently reported by sanex."),
    )
    name = models.CharField(
        verbose_name=_("Display name"),
        max_length=256,
        help_text=_("Display name most recently reported by sanex."),
    )
    present = models.BooleanField(
        verbose_name=_("Present"),
        default=True,
        help_text=_("Whether the account is present in the latest complete snapshot."),
    )
    person = models.ForeignKey(
        Person,
        verbose_name=_("Person"),
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="accounts",
        help_text=_("Optional person to whom this concrete local account belongs."),
    )
    mode = models.CharField(_("Mode"), max_length=16, choices=AccountMode, default=AccountMode.DISABLED)
    schedule = models.ForeignKey(
        "Schedule", on_delete=models.PROTECT, null=True, blank=True, related_name="accounts",
        verbose_name=_("Schedule"),
    )

    class Meta:
        verbose_name = _("Account")
        verbose_name_plural = _("Accounts")
        ordering = ("computer", "uid")
        constraints: ClassVar[list] = [
            models.CheckConstraint(
                condition=models.Q(mode__in=AccountMode.values)
                & (~models.Q(mode=AccountMode.RESTRICT) | models.Q(schedule__isnull=False)),
                name="core_account_valid_mode",
            ),
            models.UniqueConstraint(
                fields=("computer", "uid"),
                name="core_account_computer_uid_unique",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.login} ({self.uid}@{self.computer_id})"

    def get_display_name(self) -> str:
        """Return the reported name or login for browser labels."""
        return self.name or self.login

    def update_report(self, login: str, name: str) -> None:
        """Apply mutable identity fields from one sanex account report."""
        changed_fields = []
        add_changed_field = changed_fields.append

        for field_name, value in (("login", login), ("name", name)):

            if getattr(self, field_name) != value:
                setattr(self, field_name, value)
                add_changed_field(field_name)

        is_present = self.present

        if not is_present:
            self.present = True
            add_changed_field("present")

        if changed_fields:
            self.save(update_fields=(*changed_fields, "updated"))

    def build_client_config(self) -> ClientAccount:
        """Only send a schedule when restrictions are in effect."""
        return ClientAccount(
            uid=self.uid, mode=Mode(self.mode),
            schedule=self.schedule_id if self.mode == AccountMode.RESTRICT else None,
        )

    def clean(self) -> None:
        """Never enable restrictions without an allowed interval."""
        super().clean()

        if self.mode == AccountMode.RESTRICT and (
            not self.schedule_id or not self.schedule.intervals.filter(enabled=True).exists()
        ):
            raise ValidationError({"schedule": _("Choose a schedule with allowed times.")})
