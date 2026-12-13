"""Clear login throttling for an address or a username.

    python manage.py unlock_login --ip 203.0.113.7
    python manage.py unlock_login --username alice

Use this when a community centre or household has been locked out, or when a
member has forgotten their password several times in one hour.
"""

from __future__ import annotations

from django.core.management.base import BaseCommand, CommandError

from mlets.web.core.throttle import unlock


class Command(BaseCommand):
    help = "Clear failed sign-ins for an IP address or a username."

    def add_arguments(self, parser) -> None:
        parser.add_argument("--ip", default=None, help="The address to unlock.")
        parser.add_argument("--username", default=None, help="The username to unlock.")

    def handle(self, *args, **options) -> None:
        if not options["ip"] and not options["username"]:
            raise CommandError("Give --ip, --username, or both.")
        count = unlock(ip=options["ip"], username=options["username"])
        self.stdout.write(self.style.SUCCESS(f"Cleared {count} failed sign-in(s)."))
