"""Forms for managing people."""

from django.utils.translation import gettext_lazy as _, pgettext_lazy

from ..models import Account, Person
from .account_choices import AccountChoiceField
from .base import SaneaModelForm

class PersonForm(SaneaModelForm):
    """Edit fields owned directly by a person."""

    account = AccountChoiceField(
        queryset=Account.objects.none(), label=_("Account"), required=False,
        empty_label=_("Link later"), help_text=_("This creates a profile in Sanea, not a login on the computer."),
    )

    def __init__(self, *args: object, **kwargs: object) -> None:
        super().__init__(*args, **kwargs)

        if self.instance.pk:
            del self.fields["account"]

        else:
            self.fields["account"].queryset = Account.objects.filter(person=None).select_related("computer")

    class Meta:
        model = Person
        fields = ("name",)
        labels = {"name": pgettext_lazy("person", "Name")}
        help_texts = {"name": ""}
