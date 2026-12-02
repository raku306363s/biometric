import hashlib
from datetime import datetime

from django.http import HttpResponse, JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.db import transaction

from django.db.models import Q

from .models import (
    BiometricDevice,
    DeviceRequestLog,
    AttendancePunch,
    DeviceUser,
    EmployeePinMapping,
)


@csrf_exempt
def adms_receiver(request, endpoint=None):
    serial = (
        request.GET.get("SN")
        or request.POST.get("SN")
        or request.headers.get("SN", "")
    )

    device = None
    if serial:
        device = BiometricDevice.objects.filter(
            serial_number=serial,
            is_active=True
        ).first()

    remote_ip = request.META.get("REMOTE_ADDR")
    raw_body = request.body[:1048576].decode(
        "utf-8", errors="replace"
    )

    with transaction.atomic():
        DeviceRequestLog.objects.create(
            device=device,
            serial_number=serial,
            remote_ip=remote_ip,
            method=request.method,
            path=request.path,
            query_string=request.META.get("QUERY_STRING", ""),
            content_type=request.content_type or "",
            raw_body=raw_body,
        )

        if device:
            device.last_seen = timezone.now()
            device.save(update_fields=["last_seen"])

        # Process only attendance uploads.
        if (
            request.method == "POST"
            and request.GET.get("table", "").upper() == "ATTLOG"
        ):
            for line in raw_body.splitlines():
                line = line.strip()

                if not line:
                    continue

                # ATTLOG fields are TAB-separated.
                fields = [field.strip() for field in line.split("\t")]

                # Expected: PIN, datetime, status, verify,
                # followed by five additional fields.
                if len(fields) != 9:
                    continue

                employee_pin = fields[0]

                try:
                    punch_dt = datetime.strptime(
                        fields[1], "%Y-%m-%d %H:%M:%S"
                    )
                except ValueError:
                    continue

                punch_dt = timezone.make_aware(
                    punch_dt,
                    timezone.get_current_timezone()
                )

                transaction_key = hashlib.sha256(
                    f"{serial}|{line}".encode("utf-8")
                ).hexdigest()

                AttendancePunch.objects.get_or_create(
                    transaction_key=transaction_key,
                    defaults={
                        "device": device,
                        "employee_pin": employee_pin,
                        "punch_time": punch_dt,
                        "punch_state": fields[2],
                        "verify_type": fields[3],
                        "raw_data": line,
                    }
                )

    return HttpResponse("OK", content_type="text/plain")


def health(request):
    return JsonResponse({
        "status": "healthy",
        "application": "WiSilica Biometric Integration",
        "timezone": "Asia/Kolkata",
    })

def dashboard_api(request):
    from datetime import timedelta
    from django.db.models import Count

    if request.method != "GET":
        return JsonResponse({"error": "Method not allowed"}, status=405)

    now = timezone.now()
    online_cutoff = now - timedelta(minutes=2)

    devices = BiometricDevice.objects.all().order_by("name")

    device_data = []
    online_count = 0

    for device in devices:
        is_online = (
            device.is_active
            and device.last_seen is not None
            and device.last_seen >= online_cutoff
        )

        if is_online:
            online_count += 1

        device_data.append({
            "id": device.id,
            "name": device.name,
            "serial_number": device.serial_number,
            "ip_address": device.ip_address,
            "port": device.port,
            "is_active": device.is_active,
            "is_online": is_online,
            "last_seen": (
                timezone.localtime(device.last_seen).isoformat()
                if device.last_seen else None
            ),
        })

    attendance = (
        AttendancePunch.objects
        .select_related("device")
        .order_by("-punch_time", "-received_at")[:10]
    )

    recent_attendance = []

    for punch in attendance:
        local_punch_time = (
            timezone.localtime(punch.punch_time)
            if punch.punch_time else None
        )

        recent_attendance.append({
            "id": punch.id,
            "employee_pin": punch.employee_pin,
            "device_name": punch.device.name if punch.device else "Unknown",
            "punch_time": (
                local_punch_time.isoformat()
                if local_punch_time else None
            ),
            "date": (
                local_punch_time.strftime("%d %b %Y")
                if local_punch_time else None
            ),
            "time": (
                local_punch_time.strftime("%H:%M:%S")
                if local_punch_time else None
            ),
            "synced_to_hrms": punch.synced_to_hrms,
        })

    return JsonResponse({
        "generated_at": timezone.localtime(now).isoformat(),
        "statistics": {
            "registered_devices": devices.count(),
            "active_devices": devices.filter(is_active=True).count(),
            "online_devices": online_count,
            "attendance_records": AttendancePunch.objects.count(),
            "unique_employee_pins": (
                AttendancePunch.objects
                .values("employee_pin")
                .distinct()
                .count()
            ),
        },
        "devices": device_data,
        "recent_attendance": recent_attendance,
    })


def devices_api(request):
    if request.method != "GET":
        return JsonResponse({"error": "Method not allowed"}, status=405)

    devices = BiometricDevice.objects.all().order_by("name")

    device_data = []
    for device in devices:
        is_online = (
            device.is_active
            and device.last_seen is not None
            and device.last_seen >= timezone.now() - timezone.timedelta(minutes=2)
        )

        device_data.append({
            "id": device.id,
            "name": device.name,
            "serial_number": device.serial_number,
            "ip_address": device.ip_address,
            "port": device.port,
            "is_active": device.is_active,
            "is_online": is_online,
            "last_seen": (
                timezone.localtime(device.last_seen).isoformat()
                if device.last_seen else None
            ),
            "created_at": timezone.localtime(device.created_at).isoformat(),
        })

    logs = (
        DeviceRequestLog.objects
        .select_related("device")
        .order_by("-received_at")[:50]
    )

    communication_data = []
    for log in logs:
        communication_data.append({
            "id": log.id,
            "device_name": log.device.name if log.device else "Unknown device",
            "serial_number": log.serial_number,
            "remote_ip": log.remote_ip,
            "method": log.method,
            "path": log.path,
            "received_at": timezone.localtime(log.received_at).isoformat(),
        })

    return JsonResponse({
        "count": len(device_data),
        "devices": device_data,
        "recent_communications": communication_data,
    })


def device_detail_api(request, device_id):
    if request.method != "GET":
        return JsonResponse({"error": "Method not allowed"}, status=405)

    from django.shortcuts import get_object_or_404

    device = get_object_or_404(BiometricDevice, id=device_id)

    logs = (
        DeviceRequestLog.objects
        .filter(device=device)
        .order_by("-received_at")[:100]
    )

    is_online = (
        device.is_active
        and device.last_seen is not None
        and device.last_seen >= timezone.now() - timezone.timedelta(minutes=2)
    )

    communications = []
    for log in logs:
        communications.append({
            "id": log.id,
            "method": log.method,
            "path": log.path,
            "remote_ip": log.remote_ip,
            "received_at": timezone.localtime(log.received_at).isoformat(),
        })

    return JsonResponse({
        "device": {
            "id": device.id,
            "name": device.name,
            "serial_number": device.serial_number,
            "ip_address": device.ip_address,
            "port": device.port,
            "is_active": device.is_active,
            "is_online": is_online,
            "last_seen": (
                timezone.localtime(device.last_seen).isoformat()
                if device.last_seen else None
            ),
            "created_at": timezone.localtime(device.created_at).isoformat(),
        },
        "communication_count": len(communications),
        "communications": communications,
    })


def device_users_api(request):
    """Read-only list of users registered on biometric devices."""
    if request.method != "GET":
        return JsonResponse({"error": "Method not allowed"}, status=405)

    users = DeviceUser.objects.select_related("device")

    device_id = request.GET.get("device_id", "").strip()
    if device_id:
        try:
            users = users.filter(device_id=int(device_id))
        except ValueError:
            return JsonResponse({"error": "Invalid device_id"}, status=400)

    search = request.GET.get("search", "").strip()[:100]
    if search:
        users = users.filter(
            Q(pin__icontains=search)
            | Q(name__icontains=search)
            | Q(card_number__icontains=search)
        )

    total = users.count()
    users = users.order_by("device__name", "pin")[:500]

    results = []
    for user in users:
        results.append({
            "id": user.id,
            "device_id": user.device_id,
            "device_name": user.device.name,
            "pin": user.pin,
            "name": user.name,
            "card_number": user.card_number,
            "privilege": user.privilege,
            "last_seen_on_device": (
                timezone.localtime(user.last_seen_on_device).isoformat()
                if user.last_seen_on_device else None
            ),
        })

    return JsonResponse({
        "count": total,
        "returned": len(results),
        "limit": 500,
        "device_users": results,
    })



def employee_mappings_api(request):
    """Read-only list of device PIN to employee-code mappings."""
    if request.method != "GET":
        return JsonResponse({"error": "Method not allowed"}, status=405)

    mappings = (
        EmployeePinMapping.objects
        .select_related("device")
        .order_by("employee_code", "device__name")
    )

    device_id = request.GET.get("device_id", "").strip()
    if device_id:
        try:
            mappings = mappings.filter(device_id=int(device_id))
        except ValueError:
            return JsonResponse({"error": "Invalid device_id"}, status=400)

    status = request.GET.get("status", "").strip().upper()
    if status:
        if status not in {"PENDING", "VERIFIED", "REJECTED"}:
            return JsonResponse({"error": "Invalid mapping status"}, status=400)
        mappings = mappings.filter(status=status)

    results = []
    for mapping in mappings:
        results.append({
            "id": mapping.id,
            "employee_code": mapping.employee_code,
            "device_id": mapping.device_id,
            "device_name": mapping.device.name,
            "device_pin": mapping.device_pin,
            "status": mapping.status,
            "verified_at": (
                timezone.localtime(mapping.verified_at).isoformat()
                if mapping.verified_at else None
            ),
            "notes": mapping.notes,
            "created_at": timezone.localtime(mapping.created_at).isoformat(),
        })

    return JsonResponse({
        "count": len(results),
        "mappings": results,
    })
