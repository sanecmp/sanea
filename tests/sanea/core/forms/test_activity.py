"""Tests for siteforms activity filters."""

from datetime import date

import pytest
from django.utils import timezone

from sanea.core.forms import ActivityFilterForm
from sanea.core.forms.base import SaneaForm
from sanea.core.models import Account, Computer, Person


@pytest.mark.parametrize(
    ("period", "since"),
    [("today", date(2026, 1, 3)), ("7-days", date(2025, 12, 28)), ("30-days", date(2025, 12, 5))],
)
def test_activity_presets_include_today_and_only_complete_calendar_dates(period: str, since: date) -> None:
    form = ActivityFilterForm({"period": period})

    assert form.is_valid(), form.errors.as_json()
    assert form.fields["period"].initial == "today"
    assert list(dict(form.fields["period"].choices)) == ["today", "7-days", "30-days", "day"]
    assert form.get_date_range(date(2026, 1, 3)) == (since, date(2026, 1, 4))

def test_activity_filter_uses_siteforms_and_returns_selected_scope(
    activity_filter_records: dict[str, Account | Computer | Person],
) -> None:
    account = activity_filter_records["account"]
    form = ActivityFilterForm(
        {
            "person": activity_filter_records["person"].pk,
            "computer": activity_filter_records["computer"].pk,
            "account": account.pk,
            "period": ActivityFilterForm.PERIOD_7_DAYS,
        }
    )

    assert isinstance(form, SaneaForm)
    assert form.is_valid(), form.errors.as_json()
    assert list(form.get_accounts()) == [account]
    assert form.get_date_range(date(2026, 10, 3)) == (
        date(2026, 9, 27),
        date(2026, 10, 4),
    )

def test_activity_filter_rejects_account_outside_selected_user(
    activity_filter_records: dict[str, Account | Computer | Person],
) -> None:
    form = ActivityFilterForm(
        {
            "person": activity_filter_records["other_person"].pk,
            "account": activity_filter_records["account"].pk,
            "period": ActivityFilterForm.PERIOD_TODAY,
        }
    )

    assert not form.is_valid()
    assert "account" in form.errors

@pytest.mark.parametrize("name", ["Alex", ""], ids=["display-name", "login"])
def test_activity_filter_identifies_accounts_by_name_and_computer(
    activity_filter_records: dict[str, Account | Computer | Person],
    name: str,
) -> None:
    account = activity_filter_records["account"]
    account.name = name
    account.save()
    form = ActivityFilterForm()

    content = f"{form}"

    assert f"{name or account.login} · study-pc" in content
    assert "Maya · spare-pc" in content
    assert f"{account.uid}@{account.computer_id}" not in content

def test_activity_filter_selects_one_explicit_day() -> None:
    form = ActivityFilterForm({"period": "day", "day": "2024-02-29"})

    assert form.is_valid(), form.errors.as_json()
    assert form.get_date_range(date(2026, 10, 24)) == (date(2024, 2, 29), date(2024, 3, 1))
    assert "data-period-date" in f"{form}"
    assert "type=\"date\"" in f"{form}"

@timezone.override("Pacific/Apia")
@pytest.mark.parametrize("day", ["", "2026-02-29", "24.10.2026", "0001-01-01", "2011-12-30"])
def test_activity_filter_requires_a_valid_iso_day(day: str) -> None:
    form = ActivityFilterForm({"period": "day", "day": day})

    assert not form.is_valid()
    assert "day" in form.errors

    with pytest.raises(ValueError, match="activity filters must be valid"):
        form.get_date_range(date(2026, 10, 24))
