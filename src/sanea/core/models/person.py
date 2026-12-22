"""Person model."""

from django.db import models
from django.utils.translation import gettext_lazy as _

from .base import TimestampedModel


class Person(TimestampedModel):
    """A person whose local operating-system accounts can span computers."""

    name = models.CharField(
        verbose_name=_("Name"),
        max_length=160,
        help_text=_("Name shown to the parent in the browser interface."),
    )

    class Meta:
        verbose_name = _("Person")
        verbose_name_plural = _("People")
        ordering = ("name", "pk")

    def __str__(self) -> str:
        return self.name
