"""Add an entrance terminal and choose what each device is used for."""

import ipaddress
import uuid
from datetime import date, datetime, time

from django.http import JsonResponse
from django.utils import timezone

from .models import BiometricDevice


def save_device(request):
    """
    POST {"id"?, "name", "ip_address", "port", "purpose": "ATTENDANCE" | "DOOR",
          "door_only_from": "YYYY-MM-DD", "serial_number"?}

    Without an id a new Hikvision terminal is added. For a device used for
    door access only, punches before door_only_from keep counting as
    attendance.
    """
    from .views import _json_body, device_payload

    if request.method != "POST":
        return JsonResponse({"error": "Method not allowed"}, status=405)
    data = _json_body(request)
    if data is None:
        return JsonResponse({"error": "Invalid request"}, status=400)

    def error(message, status=400):
        return JsonResponse({"error": message}, status=status)

    if data.get("id"):
        try:
            device = BiometricDevice.objects.get(id=int(data["id"]))
        except (ValueError, TypeError, BiometricDevice.DoesNotExist):
            return error("Unknown device.", 404)
    else:
        serial = str(data.get("serial_number") or "").strip()[:100]
        if serial and BiometricDevice.objects.filter(serial_number=serial).exists():
            return error("A device with this serial number already exists.", 409)
        device = BiometricDevice(
            protocol=BiometricDevice.HIKVISION,
            serial_number=serial or f"{BiometricDevice.PENDING_SERIAL}{uuid.uuid4().hex[:12]}",
        )

    name = str(data.get("name") or "").strip()
    if not name or len(name) > 100:
        return error("Enter a device name of up to 100 characters.")
    try:
        address = str(ipaddress.ip_address(str(data.get("ip_address") or "").strip()))
    except ValueError:
        return error("Enter a valid IP address, for example 192.168.1.50.")
    try:
        port = int(data.get("port") or 0)
    except (ValueError, TypeError):
        port = 0
    if not 1 <= port <= 65535:
        return error("Enter a port between 1 and 65535.")

    purpose = data.get("purpose")
    if purpose not in dict(BiometricDevice.PURPOSE_CHOICES):
        return error("Choose what the device is used for.")
    door_only_from = None
    if purpose == BiometricDevice.DOOR:
        try:
            day = date.fromisoformat(str(data.get("door_only_from") or ""))
        except ValueError:
            return error("Choose the date the device became door access only.")
        door_only_from = timezone.make_aware(datetime.combine(day, time.min))

    if (
        device.protocol == BiometricDevice.HIKVISION
        and BiometricDevice.objects.filter(
            protocol=BiometricDevice.HIKVISION, ip_address=address
        ).exclude(id=device.id).exists()
    ):
        return error("Another entrance terminal already uses this IP address.", 409)

    device.name = name
    device.ip_address = address
    device.port = port
    device.purpose = purpose
    device.door_only_from = door_only_from
    created = device.pk is None
    if created:
        device.save()
    else:
        # Named fields only: the poller updates the other columns.
        device.save(update_fields=[
            "name", "ip_address", "port", "purpose", "door_only_from",
        ])
    return JsonResponse({"device": device_payload(device)}, status=201 if created else 200)
