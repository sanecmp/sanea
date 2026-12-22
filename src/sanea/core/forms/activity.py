"""Activity report filter form."""

from datetime import date, datetime, time, timedelta

from django import forms
from django.core.exceptions import ValidationError
from django.db.models import QuerySet
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from ...utils.periods import ReportingPeriod
from ..models import Account, AccountMode, Computer, Person
from .account_choices import AccountChoiceField
from .period import PeriodFilterForm


class ActivityFilterForm(PeriodFilterForm):
    """Select the monitored accounts and local-date reporting period."""

    PERIOD_TODAY = ReportingPeriod.TODAY
    PERIOD_7_DAYS = ReportingPeriod.DAYS_7
    PERIOD_30_DAYS = ReportingPeriod.DAYS_30
    PERIOD_INITIAL = PERIOD_TODAY
    PERIOD_PRESETS = (
        (PERIOD_TODAY.value, PERIOD_TODAY.label),
        (PERIOD_7_DAYS.value, _("7 days")),
        (PERIOD_30_DAYS.value, _("30 days")),
    )

    person = forms.ModelChoiceField(
        label=_("User"),
        queryset=Person.objects.none(),
        required=False,
        empty_label=_("All users"),
    )
    computer = forms.ModelChoiceField(
        label=_("Computer"),
        queryset=Computer.objects.none(),
        required=False,
        empty_label=_("All computers"),
    )
    account = AccountChoiceField(
        label=_("Account"),
        queryset=Account.objects.none(),
        required=False,
        empty_label=_("All accounts"),
    )

    field_order = ("person", "computer", "account", "period", "day")

    def __init__(self, *args: object, **kwargs: object) -> None:
        super().__init__(*args, **kwargs)
        monitored_accounts = Account.objects.exclude(mode=AccountMode.DISABLED)
        fields = self.fields

        for name in ("person", "computer", "account"):
            fields[name].widget.attrs["class"] = "select w-full"

        fields["person"].queryset = Person.objects.filter(
            accounts__in=monitored_accounts
        ).distinct()
        fields["computer"].queryset = Computer.objects.filter(
            accounts__in=monitored_accounts
        ).distinct()
        fields["account"].queryset = monitored_accounts.select_related(
            "computer",
            "person",
        )

    def clean_day(self) -> date | None:
        """Reject days outside the observation epoch or skipped by a timezone change."""
        day = self.cleaned_data["day"]

        if day is not None:
            midnight = datetime.combine(day, time.min, timezone.get_current_timezone())

            if not 0 <= midnight.timestamp() < (midnight + timedelta(days=1)).timestamp():
                raise ValidationError(self.fields["day"].error_messages["invalid"], code="invalid")

        return day

    def clean(self) -> dict[str, object]:
        """Reject an account outside the selected user or computer."""
        cleaned_data = super().clean()
        account = cleaned_data.get("account")
        person = cleaned_data.get("person")
        computer = cleaned_data.get("computer")

        options = self.fields["account"].queryset

        if person is not None:
            options = options.filter(person=person)

        if computer is not None:
            options = options.filter(computer=computer)

        self.fields["account"].queryset = options

        if account is not None:

            if person is not None and account.person_id != person.pk:
                self.add_error(
                    "account",
                    ValidationError(_("The account does not belong to this user.")),
                )

            if computer is not None and account.computer_id != computer.pk:
                self.add_error(
                    "account",
                    ValidationError(_("The account does not belong to this computer.")),
                )

        return cleaned_data

    def get_accounts(self) -> QuerySet[Account]:
        """Return monitored accounts matching the validated selections."""

        if not self.is_valid():
            raise ValueError("activity filters must be valid")

        accounts = Account.objects.exclude(mode=AccountMode.DISABLED)
        cleaned_data = self.cleaned_data
        person = cleaned_data["person"]
        computer = cleaned_data["computer"]
        account = cleaned_data["account"]

        if person is not None:
            accounts = accounts.filter(person=person)

        if computer is not None:
            accounts = accounts.filter(computer=computer)

        if account is not None:
            accounts = accounts.filter(pk=account.pk)

        return accounts

    def get_date_range(self, today: date) -> tuple[date, date]:
        """Return an inclusive start and exclusive end for the selected period."""

        if not self.is_valid():
            raise ValueError("activity filters must be valid")

        if bounds := self.get_selected_day_range():
            return bounds

        period = ReportingPeriod(self.cleaned_data["period"])
        days = period.get_day_count()

        if days is None:
            raise ValueError("activity period must have a day count")

        return today - timedelta(days=days - 1), today + timedelta(days=1)
