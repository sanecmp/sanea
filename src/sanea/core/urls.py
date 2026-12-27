"""Browser and sanex client routes for the sanea core application."""

from django.urls import include, path

from .views import (
    account_limits,
    activity_details,
    assign_user,
    client_activity,
    client_log,
    client_register,
    client_register_confirm,
    client_sync,
    computer_commands,
    computers,
    dashboard,
    edit_schedule,
    people,
    quick_limit,
    save_exclusions,
    sign_in,
    sign_out,
)

app_name = "core"

urlpatterns = [
    path("client/", include([
        path("activity/", include([
            path("<int:uid>", client_activity, name="client_activity"),
        ])),
        path("log", client_log, name="client_log"),
        path("register", client_register, name="client_register"),
        path("register/confirm", client_register_confirm, name="client_register_confirm"),
        path("sync", client_sync, name="client_sync"),
    ])),
    path("", dashboard, name="dashboard"),
    path("people/", include([
        path("", people, name="people"),
        path("schedules/", include([
            path("new/", edit_schedule, name="new_schedule"),
            path("<int:schedule_pk>/", edit_schedule, name="edit_schedule"),
        ])),
        path("assign/", assign_user, name="assign_user"),
    ])),
    path("computers/", include([
        path("", computers, name="computers"),
        path("commands/", computer_commands, name="computer_commands"),
    ])),
    path("accounts/", include([
        path("<int:account_pk>/activity/", include([
            path("", activity_details, name="session_details"),
            path("<int:run_pk>/", activity_details, name="application_details"),
        ])),
        path("<int:account_pk>/limits/", include([
            path("", account_limits, name="account_limits"),
            path("applications/<int:run_pk>/", quick_limit, name="quick_limit"),
        ])),
    ])),
    path("exclusions/", save_exclusions, name="save_exclusions"),
    path("signin/", sign_in, name="sign_in"),
    path("signout/", sign_out, name="sign_out"),
]
