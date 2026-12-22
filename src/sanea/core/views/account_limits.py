"""Shared schedules and limits for individual computer accounts."""

from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import HttpRequest, HttpResponse, HttpResponseNotAllowed, JsonResponse, QueryDict
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.translation import gettext_lazy as _
from django.views.decorators.http import require_http_methods

from ...exceptions import ComputerConfigError
from ..forms.account_limits import AccountLimitsForm, NamedScheduleForm
from ..forms.quick_limit import QuickLimitForm
from ..models import Account, ApplicationRun, Person, PrcExclusion, Schedule
from .access import management_required
from .base import ManagedView


class AccountLimitsView(ManagedView):
    """Edit a local account and publish explicitly scoped schedule changes."""

    def dispatch(self, request: HttpRequest, **kwargs: object) -> HttpResponse:
        """Show the card or validate and publish all changes together."""

        if request.method not in ("GET", "POST"):
            return HttpResponseNotAllowed(("GET", "POST"))

        account = get_object_or_404(
            Account.objects.select_related("computer", "person", "schedule"), pk=kwargs["account_pk"],
        )
        form = AccountLimitsForm(request.POST if request.method == "POST" else None, account=account)

        navigation = {}
        origin = request.GET.get("from")
        return_url, return_label = reverse("core:people"), _("All users")

        if origin == "computers":
            navigation["from"] = origin
            return_url, return_label = reverse("core:computers"), _("Computers")

        elif origin == "activity":
            filters = QueryDict(request.GET.get("filters", ""))
            query = {key: filters[key] for key in ("account", "computer", "person", "day", "period") if key in filters}
            return_url, return_label = reverse("core:dashboard", query=query), _("Activity")
            navigation = {"from": origin, "filters": return_url.partition("?")[2]}

        if request.method == "POST":
            failure = save_limits(form)

            if failure is not None:
                return failure

            url = reverse("core:account_limits", args=(account.pk,), query={**navigation, "saved": 1})
            return JsonResponse({"url": url}) if request.headers.get("Accept") == "application/json" else redirect(url)

        return render(request, "sanea/accounts/limits.html", {
            "save_url": reverse("core:account_limits", args=(account.pk,), query=navigation),
            "section": {"activity": "dashboard", "computers": "computers"}.get(origin, "people"),
            "return_url": return_url,
            "return_label": return_label,
            "people": Person.objects.all(),
            "exclusions": PrcExclusion.get_names(),
            "page_title": account.person.name if account.person_id else account.name or account.login,
            "account": account,
            "sources": Schedule.objects.exclude(pk=account.schedule_id),
            "limits_form": form,
            "message": _("Account settings saved.") if request.GET.get("saved") else "",
        })

@management_required
@require_http_methods(["GET", "POST"])
def edit_schedule(request: HttpRequest, schedule_pk: int | None = None) -> HttpResponse:
    """Create or edit a weekly schedule, with or without recipients."""
    schedule = get_object_or_404(Schedule, pk=schedule_pk) if schedule_pk is not None else None
    form = NamedScheduleForm(request.POST if request.method == "POST" else None, schedule=schedule)
    return_url = reverse("core:people", query={"schedules": 1})

    if request.method == "POST":
        failure = save_limits(form)

        if failure is not None:
            return failure

        return JsonResponse({"url": return_url})

    if request.GET.get("draft"):
        return JsonResponse(form.draft)

    return render(request, "sanea/accounts/limits.html", {
        "save_url": request.path,
        "section": "people",
        "return_url": return_url,
        "return_label": _("Shared schedules"),
        "page_title": _("Edit schedule") if schedule else _("New schedule"),
        "exclusions": PrcExclusion.get_names(),
        "schedule": schedule,
        "limits_form": form,
    })

def save_limits(form: AccountLimitsForm | NamedScheduleForm | QuickLimitForm) -> JsonResponse | None:
    """Return the same validation and conflict responses for all entry points."""

    if not form.is_valid():
        messages = list(dict.fromkeys(message for group in form.errors.values() for message in group))
        return JsonResponse({"error": " ".join(messages)}, status=400, json_dumps_params={"ensure_ascii": False})

    try:
        form.save()

    except ValidationError as error:
        status = 409 if getattr(error, "code", None) == "stale" else 400
        return JsonResponse({"error": " ".join(error.messages)}, status=status)

    except (ComputerConfigError, ValueError):
        return JsonResponse({"error": _("Check the schedule and application limits.")}, status=400)

    return None

@management_required
@transaction.atomic
def quick_limit(request: HttpRequest, account_pk: int, run_pk: int) -> HttpResponse:
    """Pin the observed launch and all catalogue lookups to one SQLite transaction."""

    if request.method not in ("GET", "POST"):
        return HttpResponseNotAllowed(("GET", "POST"))

    run = get_object_or_404(
        ApplicationRun.objects.select_related("account__computer", "account__person", "account__schedule"),
        pk=run_pk, account_id=account_pk,
    )
    form = QuickLimitForm(request.POST if request.method == "POST" else None, run=run)

    if request.method == "GET":
        return JsonResponse(form.draft)

    return save_limits(form) or JsonResponse({"ok": True})

account_limits = AccountLimitsView().as_view()
