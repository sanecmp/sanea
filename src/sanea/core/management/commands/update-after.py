"""Non-interactive preparation after a release switch."""

from ..prepare import PrepareCommand


class Command(PrepareCommand):
    help = "Apply migrations and refresh static files and local hosts after an update."
    create_admin = False
