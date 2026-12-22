"""Small independent edits from the activity and account screens."""

import json

from django import forms
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import HttpRequest, JsonResponse
from django.shortcuts import get_object_or_404
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from ..models import Account, Person, PrcExclusion
from .access import management_required


class AssignmentForm(forms.Form):
    """Change only the profile reference, never copy a template implicitly."""

    account = forms.IntegerField(min_value=1)
    previous = forms.IntegerField(min_value=1, required=False)
    person = forms.ModelChoiceField(queryset=Person.objects.all(), required=False)
    name = forms.CharField(max_length=160, required=False)

    def clean(self) -> dict:
        data = super().clean()

        if data.get("name") and data.get("person"):
            raise ValidationError(_("Choose an existing user or enter a new name."))

        return data

@management_required
@require_POST
@transaction.atomic
def assign_user(request: HttpRequest) -> JsonResponse:
    """Assign a profile without overwriting a concurrent reassignment."""
    form = AssignmentForm(request.POST)

    if not form.is_valid() or "previous" not in request.POST or not (
        "person" in request.POST or form.cleaned_data["name"]
    ):
        return JsonResponse({"error": _("Check the user and account.")}, status=400)

    data = form.cleaned_data
    account = get_object_or_404(Account.objects.select_for_update(), pk=data["account"])

    if account.person_id != data["previous"]:
        return JsonResponse({"error": _("The assignment changed. Reload the page.")}, status=409)

    person = data["person"]

    if data["name"]:
        person = Person.objects.create(name=data["name"])

    account.person = person
    account.save(update_fields=("person", "updated"))
    return JsonResponse({"id": account.person_id, "name": person.name if person else account.get_display_name()})

@management_required
@require_POST
def save_exclusions(request: HttpRequest) -> JsonResponse:
    """Apply a complete, validated list to all computers in one transaction."""
    try:
        previous = json.loads(request.POST.get("previous", ""))
        names = json.loads(request.POST.get("names", ""))

        if not isinstance(names, list) or not all(isinstance(name, str) for name in names):
            raise ValueError

        result = PrcExclusion.replace_names(previous, names)

    except (ValueError, ValidationError) as error:
        message = error.messages[0] if isinstance(error, ValidationError) else _("Invalid process list.")
        return JsonResponse({"error": message}, status=400)

    return JsonResponse({"names": result})
