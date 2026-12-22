"""Globally ignored process names sent to every sanex computer."""

from django.apps import apps
from django.core.exceptions import ValidationError
from django.core.validators import MaxLengthValidator
from django.db import models, transaction
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from .base import TimestampedModel

DEFAULT_IGNORED_PRCS = (
    "gnome-control-c",
    "gnome-software",
    "gnome-system-mo",
    "gnome-tweaks",
    "nautilus",
)

class PrcExclusion(TimestampedModel):
    """One exact Linux process name excluded from activity accounting."""

    prc_name = models.CharField(
        verbose_name=_("Process name"),
        max_length=15,
        unique=True,
        validators=[MaxLengthValidator(15)],
        help_text=_(
            "Exact case-sensitive name from /proc/PID/comm, up to 15 characters."
        ),
    )
    apply = models.BooleanField(
        verbose_name=_("Ignore process"),
        default=True,
        editable=False,
        help_text=_("Include this exact name in configurations sent to sanex."),
    )

    class Meta:
        verbose_name = _("Ignored process")
        verbose_name_plural = _("Ignored processes")
        ordering = ("prc_name", "pk")

    def __str__(self) -> str:
        return self.prc_name

    @classmethod
    def get_names(cls) -> tuple[str, ...]:
        """Return all ignored names in deterministic configuration order."""
        return tuple(
            cls.objects.filter(apply=True)
            .order_by("prc_name", "pk")
            .values_list("prc_name", flat=True)
        )

    @classmethod
    @transaction.atomic
    def replace_names(cls, previous: list[str], names: list[str]) -> tuple[str, ...]:
        """Keep disabled defaults from being re-enabled and publish one configuration per computer."""
        current = cls.get_names()

        if previous != list(current):
            raise ValidationError(_("Exclusions changed. Reload the page."))

        field = cls._meta.get_field("prc_name")
        cleaned = [field.clean(name.strip(), None) for name in names]

        if len(set(cleaned)) != len(cleaned) or any("\x00" in name for name in cleaned):
            raise ValidationError(_("Check the process names and remove duplicates."))

        if set(cleaned) != set(current):
            cls.objects.filter(apply=True).exclude(prc_name__in=cleaned).update(apply=False, updated=timezone.now())

            for name in set(cleaned) - set(current):
                cls.objects.update_or_create(prc_name=name, defaults={"apply": True})

            computer_model = apps.get_model("core", "Computer")
            computer_model.materialize_configs(computer_model.objects.values_list("pk", flat=True))

        return cls.get_names()

    @classmethod
    def install_defaults(cls) -> None:
        """Create packaged defaults without re-enabling user-disabled rows."""

        for prc_name in DEFAULT_IGNORED_PRCS:
            cls.objects.get_or_create(prc_name=prc_name)
