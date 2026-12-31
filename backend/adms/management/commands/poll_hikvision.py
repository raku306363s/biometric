"""Collect punches from Hikvision terminals, once or continuously."""

import logging
import time

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import close_old_connections

from adms.hikvision import HikvisionAuthError, HikvisionError
from adms.hikvision_sync import poll_device, set_status
from adms.models import BiometricDevice

logger = logging.getLogger(__name__)

# Identity, clock and users are refreshed this often (seconds).
FULL_EVERY = 600
# Wait after a refused password: more tries would lock the account.
AUTH_WAIT = 900


class Command(BaseCommand):
    help = "Read punches and users from Hikvision terminals."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true", help="Read once and stop.")

    def handle(self, *args, **options):
        next_full, wait_until = {}, {}
        while True:
            try:
                close_old_connections()
                self.poll_all(next_full, wait_until, verbose=options["once"])
            except Exception:
                # For example the database restarting: try again next round.
                if options["once"]:
                    raise
                logger.exception("Polling failed")
            if options["once"]:
                return
            time.sleep(settings.HIKVISION_POLL_SECONDS)

    def poll_all(self, next_full, wait_until, verbose=False):
        devices = BiometricDevice.objects.filter(
            protocol=BiometricDevice.HIKVISION, is_active=True
        )
        if verbose and not devices:
            self.stdout.write("No Hikvision terminal is registered yet.")

        for device in devices:
            now = time.monotonic()
            # A changed address is tried straight away.
            key = (device.id, device.ip_address, device.port)
            if now < wait_until.get(key, 0):
                continue
            full = now >= next_full.get(key, 0)
            try:
                received = poll_device(device, full=full)
            except HikvisionError as exc:
                next_full.pop(key, None)
                if isinstance(exc, HikvisionAuthError):
                    wait_until[key] = now + AUTH_WAIT
                set_status(device, str(exc))
                if verbose:
                    self.stdout.write(f"{device.name}: {exc}")
                continue
            if full:
                next_full[key] = now + FULL_EVERY
            if verbose:
                self.stdout.write(
                    f"{device.name}: OK, {received} punches read, "
                    f"{device.user_count} users. {device.last_error}".strip()
                )
