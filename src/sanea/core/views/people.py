"""User profiles and their local computer accounts."""

from django.db import transaction
from django.db.models import Prefetch
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_http_methods

from ..forms import PersonForm
from ..models import Account, Person, Schedule
from .access import management_required


@management_required
@require_http_methods(["GET", "POST"])
@transaction.atomic
def people(request: HttpRequest) -> HttpResponse:
    """Create or rename a profile, optionally linking a free account."""
    partial = request.ajax.for_fragment
    reference = request.POST.get("person", request.GET.get("person", ""))
    context = {"page_title": _("Users"), "people_url": reverse("core:people")}
    template = "sanea/people/index.html"

    if partial and request.ajax.source.id == "person-cancel":
        return HttpResponse()

    accounts = Account.objects.select_related("computer", "person", "schedule")

    if request.method == "GET" and request.GET.get("schedules"):
        context.update(
            show_schedules=True,
            schedules=Schedule.objects.prefetch_related(Prefetch("accounts", queryset=accounts)),
        )

        if partial:
            return render(request, "sanea/people/_schedules.html", context)

    elif reference or request.method == "POST":
        person = None

        if reference and reference != "new":

            if not reference.isdecimal() or len(reference) > 18:
                raise Http404

            person = get_object_or_404(Person, pk=reference)

        form = PersonForm(request=request, src="POST", prefix="person", instance=person, render_form_tag=False)

        if request.method == "POST" and form.is_submitted and form.is_valid():
            saved = form.save()

            if account := form.cleaned_data.get("account"):
                account.person = saved
                account.save(update_fields=("person", "updated"))

            if not partial:
                return redirect("core:people")

            context.update(message=_("Person saved."), list_oob=True)
            template = "sanea/people/_list.html"

        else:
            context.update(person=person, person_form=form)

            if partial:
                return render(request, "sanea/people/_editor.html", context)

    context.update(
        people=Person.objects.prefetch_related(Prefetch("accounts", queryset=accounts)),
        unlinked=accounts.filter(person=None),
    )
    return render(request, template, context)
