"""Schedule Sanex updates and inspect commands for registered computers."""

from urllib.parse import urlencode

from django.core.paginator import Paginator
from django.http import HttpRequest, HttpResponse, HttpResponseBadRequest, QueryDict
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.translation import gettext_lazy as _
from django.views.decorators.http import require_http_methods

from ..forms import CommandFilterForm, SanexUpdateForm
from ..models import ClientCommand, CommandStatus, GlobalUpdate
from .access import management_required

COMMAND_PAGE_SIZE = 100

def build_history_context(data: QueryDict) -> dict[str, object]:
    """Filter only the history, never the computers receiving an update."""
    form = CommandFilterForm(data or {"command_status": ""}, render_form_tag=False)
    commands = ClientCommand.get_recent(**form.get_filters()) if form.is_valid() else ()
    page = Paginator(commands, COMMAND_PAGE_SIZE).get_page(data.get("command_page"))
    filters = {name: data[name] for name in CommandFilterForm.base_fields if data.get(name)}

    return {
        "command_filter": form,
        "command_filter_query": urlencode(filters),
        "command_page": page,
        "command_rows": page.object_list,
        "commands_url": reverse("core:computer_commands"),
    }

@management_required
@require_http_methods(["GET", "POST"])
def computer_commands(request: HttpRequest) -> HttpResponse:
    """Handle commands and refresh only the affected parts of the page."""
    partial = request.ajax.for_fragment
    data = request.GET
    form = None
    result = None
    message = None

    if request.method == "POST":
        submit = request.POST.get("__submit")

        if submit == "command_repeat":
            data = request.POST
            command = get_object_or_404(ClientCommand, pk=data.get("command"), status=CommandStatus.FAILED)
            repeated = command.repeat()
            message = _("Command queued again.") if repeated.created else _("An identical command is already pending.")

        elif submit == "update":
            form = SanexUpdateForm(request=request, src="POST", submit_marker="update", render_form_tag=False)

            if form.is_submitted and form.is_valid():
                result = GlobalUpdate.activate(form.get_payload())
                form = None

        elif submit == "update_cancel":
            active = GlobalUpdate.get_active()
            result = {"cancelled": active.cancel() if active else 0}

        else:
            return HttpResponseBadRequest()

        if not partial and form is None:
            fields = (*CommandFilterForm.base_fields, "command_page")
            query = {name: data[name] for name in fields if data.get(name)}
            return redirect(reverse("core:computer_commands", query=query))

    context = build_history_context(data)
    context["message"] = message

    if partial and request.method == "GET" and request.ajax.source.id == "command-live-refresh":
        return render(request, "sanea/computers/_command_table.html", context)

    if partial and (request.method == "GET" or message is not None):
        return render(request, "sanea/computers/_command_history.html", context)

    template = "sanea/computers/commands.html"

    if partial:
        template += "#command-content"

    return render(request, template, {
        **context,
        "page_title": _("Commands"),
        "update_form": form or SanexUpdateForm(render_form_tag=False),
        "update_result": result,
        "active_update": GlobalUpdate.get_active(),
    })
