"""Global sanex update command form."""

from django import forms
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _
from pydantic import ValidationError as PydanticValidationError
from sanelib.protocol import UpdateCommandPayload

from .base import SaneaForm


class SanexUpdateForm(SaneaForm):
    """Validate a release for all allowed computers."""

    version = forms.CharField(
        label=_("Target version"),
        max_length=64,
        help_text=_("For example: 0.3.1"),
    )

    def clean_version(self) -> str:
        """Validate the version using the shared command schema."""
        try:
            return UpdateCommandPayload(version=self.cleaned_data["version"]).version

        except PydanticValidationError as error:
            raise ValidationError(_("Enter a version number, for example 0.3.1.")) from error

    def get_payload(self) -> UpdateCommandPayload:
        """Build the shared payload after successful form validation."""

        if not self.is_valid():
            raise ValueError("sanex update form must be valid")

        return UpdateCommandPayload.model_validate(self.cleaned_data)
