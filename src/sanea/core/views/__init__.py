"""Views exposed by the sanea core application."""

from .account_limits import account_limits, edit_schedule, quick_limit
from .authentication import sign_in, sign_out
from .client import client_activity, client_log, client_register, client_register_confirm, client_sync
from .computers import computers
from .computer_commands import computer_commands
from .dashboard import dashboard
from .people import people
from .workspace import assign_user, save_exclusions

__all__ = [
    "account_limits",
    "assign_user",
    "client_activity",
    "client_log",
    "client_register",
    "client_register_confirm",
    "client_sync",
    "computers",
    "computer_commands",
    "dashboard",
    "edit_schedule",
    "people",
    "quick_limit",
    "save_exclusions",
    "sign_in",
    "sign_out",
]
