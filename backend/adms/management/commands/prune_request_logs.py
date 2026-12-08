from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand
from django.utils import timezone

from adms.models import DeviceRequestLog


class Command(BaseCommand):
    help = (
        "Delete raw device request logs older than N days. "
        "Attendance punches are never touched."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--days",
            type=int,
            default=settings.ADMS_REQUEST_LOG_DAYS,
            help="Keep this many days of logs (default from ADMS_REQUEST_LOG_DAYS).",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Only report how many rows would be deleted.",
        )

    def handle(self, *args, **options):
        days = max(options["days"], 1)
        cutoff = timezone.now() - timedelta(days=days)
        old_logs = DeviceRequestLog.objects.filter(received_at__lt=cutoff)
        count = old_logs.count()

        if options["dry_run"]:
            self.stdout.write(f"{count} request logs older than {days} days would be deleted.")
            return

        old_logs.delete()
        self.stdout.write(self.style.SUCCESS(
            f"Deleted {count} request logs older than {days} days."
        ))
