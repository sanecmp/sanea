"""Consistent labels for selections covering every item."""

import pytest
from django.utils.translation import override

from sanea.core.forms import ActivityFilterForm, CommandFilterForm, IssueFilterForm
from sanea.core.forms.base import SaneaForm


@pytest.mark.parametrize(("language", "expected"), [("en", "All"), ("ru", "Все")])
@pytest.mark.parametrize(
    ("form_type", "aggregate_choices"),
    [
        (CommandFilterForm, {"command_computer": "", "command_type": "", "command_status": ""}),
        (IssueFilterForm, {"period": "all"}),
    ],
)
def test_filter_aggregate_choices_use_one_label(
    form_type: type[SaneaForm], aggregate_choices: dict[str, str], language: str, expected: str,
) -> None:

    with override(language):
        form = form_type()

        for field_name, value in aggregate_choices.items():
            assert f"{dict(form.fields[field_name].choices)[value]}" == expected

def test_activity_choices_identify_the_filter_without_an_extra_label() -> None:

    with override("ru"):
        form = ActivityFilterForm()
        choices = [str(form.fields[key].empty_label) for key in ("person", "computer", "account")]

        assert choices == ["Все пользователи", "Все компьютеры", "Все записи"]
