"""Prepare a sanea release before UMA starts the service."""

import ipaddress
import socket
import subprocess

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError

from ..models import User


class PrepareCommand(BaseCommand):
    """Prepare the database, static files and local host list for UMA."""

    create_admin: bool

    def handle(self, *args: object, **options: object) -> None:
        """Prepare new and restored installations without resetting accounts."""
        output = {"verbosity": options["verbosity"], "stdout": self.stdout, "stderr": self.stderr}

        if settings.AUTO_ALLOWED_HOSTS:
            self._save_local_hosts()

        call_command("migrate", interactive=False, **output)
        call_command("collectstatic", interactive=False, **output)

        if not self.create_admin:
            return

        administrators = User.objects.filter(is_superuser=True, is_active=True)

        if not administrators.exists():
            call_command("createsuperuser", **output)

            if not administrators.exists():
                raise CommandError("Create the first administrator in an interactive terminal")

    @staticmethod
    def _save_local_hosts() -> None:
        # The service sandbox restricts socket families. Enumerate interfaces in the hook.
        hosts = ["sanea", socket.gethostname()]
        try:
            addresses = subprocess.check_output(["/usr/bin/hostname", "-I"], text=True)

            for value in addresses.split():
                address = ipaddress.ip_address(value)

                if not (address.is_unspecified or address.is_multicast or address.is_link_local):
                    hosts.append(f"[{address}]" if address.version == 6 else f"{address}")

            (settings.STATE_DIR / "hosts").write_text("\n".join(dict.fromkeys(hosts)) + "\n")

        except (OSError, ValueError, subprocess.CalledProcessError) as error:
            raise CommandError("Unable to prepare the local host list") from error
