"""Stores punches and users read from Hikvision terminals."""

import hashlib
import json
import logging
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .hikvision import (
    HikvisionClient,
    HikvisionError,
    parse_door_event,
    parse_event,
)
from .models import AttendancePunch, BiometricDevice, DeviceUser, DoorEvent

logger = logging.getLogger(__name__)

# How far back the first connection reads.
FIRST_READ = timedelta(days=30)
# Each read starts a little before the last event seen; repeats are dropped
# by the transaction key.
OVERLAP = timedelta(minutes=10)
MAX_CLOCK_DRIFT = timedelta(minutes=2)


def make_client(device):
    if not settings.HIKVISION_PASSWORD:
        raise HikvisionError("HIKVISION_PASSWORD is not set in .env.")
    return HikvisionClient(
        device.ip_address, device.port,
        settings.HIKVISION_USERNAME, settings.HIKVISION_PASSWORD,
    )


def check_identity(device, client):
    """
    Read serial number and firmware, and make sure this is the terminal we
    expect: an IP address can end up on a different device.
    """
    info = client.device_info()
    serial = info.get("serialNumber", "")[:100]
    if not serial:
        raise HikvisionError("The terminal did not report its serial number.")

    # The label shows only the last part of the full serial number.
    known = device.serial_number
    if not device.serial_pending and not serial.upper().endswith(known.upper()):
        raise HikvisionError(
            f"The device at {device.ip_address} has serial number {serial}, "
            f"not {known}. Nothing was collected from it."
        )
    if BiometricDevice.objects.filter(serial_number=serial).exclude(id=device.id).exists():
        raise HikvisionError(f"Serial number {serial} is already registered.")

    device.serial_number = serial
    device.firmware_version = info.get("firmwareVersion", "")[:100]
    device.info_updated_at = timezone.now()
    device.save(update_fields=["serial_number", "firmware_version", "info_updated_at"])


def clock_warning(client):
    clock = client.clock(timezone.get_current_timezone())
    if clock is None:
        return "The terminal did not report its time."
    drift = clock - timezone.now()
    if abs(drift) <= MAX_CLOCK_DRIFT:
        return ""
    minutes = round(abs(drift).total_seconds() / 60)
    direction = "ahead" if drift > timedelta(0) else "behind"
    return (
        f"The terminal's clock is {minutes} minutes {direction}, so punch times "
        "are wrong. Set its time zone to India (UTC+5:30) and turn on NTP."
    )


def sync_users(device, client):
    """Mirror the terminal's user list. Returns the number of users."""
    seen = set()
    users = client.users()
    with transaction.atomic():
        for user in users:
            pin = str(user.get("employeeNo") or "").strip()[:100]
            if not pin:
                continue
            seen.add(pin)
            DeviceUser.objects.update_or_create(
                device=device,
                pin=pin,
                defaults={
                    "name": str(user.get("name") or "")[:200],
                    "privilege": "14" if user.get("localUIRight") else "0",
                },
            )
        device.registered_users.exclude(pin__in=seen).delete()
        device.user_count = len(seen)
        device.save(update_fields=["user_count"])
    return len(seen)


def _key(device, serial_no, what, moment):
    text = f"hikvision|{device.id}|{serial_no}|{what}|{int(moment.timestamp())}"
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def save_door_event(device, event):
    """Store one event if it is about the door. Returns its dict or None."""
    record = parse_door_event(event, timezone.get_current_timezone())
    if record is None:
        return None
    DoorEvent.objects.get_or_create(
        transaction_key=_key(
            device, record["serial_no"], record["event"], record["happened_at"]
        ),
        defaults={
            "device": device,
            "event": record["event"],
            "happened_at": record["happened_at"],
        },
    )
    return record


def save_event(device, event):
    """Store one event if it is a punch. Returns the punch dict or None."""
    record = parse_event(event, timezone.get_current_timezone())
    if record is None:
        return None
    # serialNo restarts when the terminal's log is cleared, so the time and
    # the PIN are part of the key too.
    key = _key(device, record["serial_no"], record["pin"], record["punch_time"])
    _, record["created"] = AttendancePunch.objects.get_or_create(
        transaction_key=key,
        defaults={
            "device": device,
            "employee_pin": record["pin"],
            "punch_time": record["punch_time"],
            "punch_state": record["state"],
            "verify_type": record["verify"],
            "raw_data": json.dumps({
                name: event[name]
                for name in ("time", "major", "minor", "serialNo", "employeeNoString",
                             "attendanceStatus", "currentVerifyMode")
                if name in event
            }),
        },
    )
    return record


def sync_events(device, client):
    """
    Collect punches and door events since the last read. Returns the number
    of new punches.
    """
    now = timezone.localtime()
    start = (
        timezone.localtime(device.event_cursor) - OVERLAP
        if device.event_cursor else now - FIRST_READ
    )
    newest = device.event_cursor
    received = 0
    for page in client.event_pages(start, now + timedelta(days=1)):
        for event in page:
            punch = save_event(device, event)
            if punch:
                received += punch["created"]
                moment = punch["punch_time"]
            else:
                door = save_door_event(device, event)
                if door is None:
                    continue
                moment = door["happened_at"]
            # A clock that runs ahead must not make us skip later punches.
            seen = min(moment, now)
            newest = max(newest, seen) if newest else seen

    # Only after the last page, so an interrupted read is repeated in full.
    if newest != device.event_cursor:
        device.event_cursor = newest
        device.save(update_fields=["event_cursor"])
    if received:
        device.last_attlog_at = now
        device.save(update_fields=["last_attlog_at"])
    return received


def poll_device(device, full=True):
    """
    Read one terminal. `full` also checks its identity and clock and
    refreshes its users. Raises HikvisionError.
    """
    client = make_client(device)
    warning = device.last_error
    if full:
        check_identity(device, client)
        warning = clock_warning(client)
    received = sync_events(device, client)
    if full:
        sync_users(device, client)
    set_status(device, warning, seen=True)
    return received


def set_status(device, message, seen=False):
    message = message[:255]
    if message and message != device.last_error:
        logger.warning("%s: %s", device.name, message)
    device.last_error = message
    fields = ["last_error"]
    if seen:
        device.last_seen = timezone.now()
        fields.append("last_seen")
    device.save(update_fields=fields)
