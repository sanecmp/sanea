"""Shared form classes and rendering configuration."""

from types import MethodType
from typing import ClassVar

from django import forms
from siteforms.composers.base import ALL_FIELDS, ALL_GROUPS, ALL_ROWS, FORM
from siteforms.composers.daisyui import Daisyui
from siteforms.fields import EnhancedField
from siteforms.toolbox import Form, ModelForm


class SaneaFormMixin:
    """Apply the common siteforms rendering policy."""

    class Composer(Daisyui):
        opt_render_form_tag = False
        opt_label_colon = False
        attrs: ClassVar[dict] = {
            ALL_FIELDS: {"class": "input w-full"},
            forms.Select: {"class": "select w-full"},
            forms.CheckboxInput: {"class": "checkbox checkbox-primary checkbox-sm"},
        }
        attrs_labels: ClassVar[dict] = {ALL_FIELDS: {"class": "text-sm font-medium"}}
        attrs_help: ClassVar[dict] = {ALL_FIELDS: {"class": "text-sm text-base-content/70"}}
        attrs_feedback: ClassVar[dict] = {
            FORM: {"class": "alert alert-error col-span-full", "role": "alert"},
            ALL_FIELDS: {"class": "text-sm text-error", "role": "alert"},
        }
        wrappers: ClassVar[dict] = {ALL_FIELDS: "<div class=\"fieldset min-w-0\">{field}</div>"}
        layout: ClassVar[dict] = {
            forms.CheckboxInput: "<div class=\"flex items-center gap-2\">{field}{label}</div>{feedback}{help}",
        }

    def __init__(self, *args: object, **kwargs: object) -> None:
        super().__init__(*args, **kwargs)

        for field in self.fields.values():
            field.get_bound_field = MethodType(EnhancedField.get_bound_field, field)

        self._bound_fields_cache.clear()

class SaneaForm(SaneaFormMixin, Form):
    """Base class for non-model sanea forms."""

class SaneaModelForm(SaneaFormMixin, ModelForm):
    """Base class for model-backed sanea forms."""

class GridModelForm(SaneaModelForm):
    """Arrange model fields in responsive rows."""

    class Composer(SaneaModelForm.Composer):
        wrappers: ClassVar[dict] = {
            ALL_ROWS: "<div class=\"form-row\">{fields}</div>",
            ALL_GROUPS: "{rows}",
        }
