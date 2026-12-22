"""Application catalogue and alternative recognition rules shared across computers."""

from django.core.exceptions import ValidationError
from django.db import models
from django.utils.translation import gettext_lazy as _
from pydantic import ValidationError as PydanticValidationError
from sanelib.protocol import MatchType as ClientMatchType
from sanelib.protocol.schedule import Application as ClientApplication
from sanelib.protocol.schedule import DetectionRule as ClientDetectionRule

from .base import TimestampedModel
from .choices import MatchType


class Application(TimestampedModel):
    """A stable catalogue identity independent of its display name and detection rules."""

    name = models.CharField(
        verbose_name=_("Name"), max_length=160,
        help_text=_("Parent-facing application name; it is not a recognition condition."),
    )

    class Meta:
        verbose_name = _("Application")
        verbose_name_plural = _("Applications")
        ordering = ("name", "pk")

    def __str__(self) -> str:
        return self.name

    def build_client_config(self) -> ClientApplication:
        """Validate all alternatives in stable order without bypassing prefetched relations."""
        detections = sorted(self.detections.all(), key=lambda rule: rule.pk) if self.pk is not None else ()
        return ClientApplication(
            ident=self.pk,
            name=self.name,
            detections=tuple(rule.build_client_config() for rule in detections),
        )

    def clean(self) -> None:
        """Validate the complete application once its rules can refer to a saved parent."""
        super().clean()

        if self._state.adding:
            return

        try:
            self.build_client_config()

        except PydanticValidationError:
            raise ValidationError(_("Provide at least one valid detection rule and remove duplicate rules.")) from None

class DetectionRule(TimestampedModel):
    """One alternative whose supplied conditions must all match the same application."""

    application = models.ForeignKey(
        Application, verbose_name=_("Application"), on_delete=models.CASCADE, related_name="detections",
    )
    app_id = models.CharField(
        verbose_name=_("Application identifier"), max_length=4_096, null=True, blank=True,
        help_text=_("Optional exact application identity from recorded activity."),
    )
    prc_name = models.CharField(
        verbose_name=_("Process name"), max_length=256, null=True, blank=True,
    )
    prc_name_match = models.CharField(
        verbose_name=_("Process name match"), max_length=16, choices=MatchType, null=True, blank=True,
    )
    exe = models.CharField(
        verbose_name=_("Executable"), max_length=4_096, null=True, blank=True,
    )
    exe_match = models.CharField(
        verbose_name=_("Executable match"), max_length=16, choices=MatchType, null=True, blank=True,
    )
    wnd_title = models.CharField(
        verbose_name=_("Window title"), max_length=512, null=True, blank=True,
    )
    wnd_title_match = models.CharField(
        verbose_name=_("Window title match"), max_length=16, choices=MatchType, null=True, blank=True,
    )

    class Meta:
        verbose_name = _("Detection rule")
        verbose_name_plural = _("Detection rules")
        ordering = ("pk",)

    def __str__(self) -> str:
        return f"{self.application_id} #{self.pk}"

    def build_client_config(self) -> ClientDetectionRule:
        """Convert stored Django choices to the strict protocol enums."""
        values = self.get_editable_values("application")

        for field in ("prc_name_match", "exe_match", "wnd_title_match"):
            method = values[field]

            if method in ClientMatchType:
                values[field] = ClientMatchType(method)

        return ClientDetectionRule.model_validate(values)

    def clean(self) -> None:
        """Apply the shared recognition contract without exposing raw condition values."""
        super().clean()

        try:
            self.build_client_config()

        except PydanticValidationError:
            raise ValidationError(
                _("Check the recognition conditions, matching methods and regular expressions."),
            ) from None
