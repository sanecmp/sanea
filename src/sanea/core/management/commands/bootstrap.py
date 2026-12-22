"""First installation and restoration from backup."""

from ..prepare import PrepareCommand


class Command(PrepareCommand):
    help = "Prepare Sanea and create the first administrator if needed."
    create_admin = True
