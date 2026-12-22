"""Dynamic navigation trees for the sanea browser interface."""

from django.utils.translation import gettext_lazy as _
from sitetree.utils import item, tree

sitetrees = (
    tree(
        "main",
        items=(
            item(
                _("Activity"),
                "core:dashboard",
                alias="dashboard",
                access_loggedin=True,
            ),
            item(
                _("Users"),
                "core:people",
                alias="people",
                access_loggedin=True,
            ),
            item(
                _("Computers"),
                "core:computers",
                alias="computers",
                access_loggedin=True,
                children=(
                    item(_("Commands"), "core:computer_commands", in_menu=False, access_loggedin=True),
                ),
            ),
        ),
    ),
)
