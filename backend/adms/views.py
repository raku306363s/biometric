import hashlib
import logging
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.http import HttpResponse, JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt

from . import protocol
from .models import (
    BiometricDevice,
    DeviceCommand,
    DeviceRequestLog,
    AttendancePunch,
    DeviceUser,
    DeviceUserChange,
    EmployeePinMapping,
)
from .device_users import apply_command_result, redact_command
from .userinfo import save_fingerprints, save_userinfo

logger = logging.getLogger(__name__)

MAX_BODY_BYTES = 1048576


def _text(body):
    return HttpResponse(body, content_type="text/plain")


def uses_full_protocol(serial):
    allowed = getattr(settings, "ADMS_FULL_PROTOCOL_SERIALS", [])
    return "*" in allowed or serial in allowed


def accepts_commands(device):
    """True if users and commands can be sent to this device."""
    return (
        device.protocol == BiometricDevice.ICLOCK
        and uses_full_protocol(device.serial_number)
    )


def is_device_online(device, now=None):
    now = now or timezone.now()
    minutes = getattr(settings, "ADMS_ONLINE_MINUTES", 2)
    return (
        device.is_active
        and device.last_seen is not None
        and device.last_seen >= now - timedelta(minutes=minutes)
    )


def save_attlog(device, serial, body):
    """Store ATTLOG lines. Returns (received, created)."""
    received = 0
    created = 0
    tz = timezone.get_current_timezone()

    for raw_line in body.splitlines():
        record = protocol.parse_attlog_line(raw_line)
        if record is None:
            if raw_line.strip():
                logger.warning("Skipped ATTLOG line from %s: %r", serial, raw_line[:200])
            continue

        received += 1

        # Same key formula as the original receiver, so records already in
        # the database are recognised when a device uploads them again.
        transaction_key = hashlib.sha256(
            f"{serial}|{record['line']}".encode("utf-8")
        ).hexdigest()

        _, was_created = AttendancePunch.objects.get_or_create(
            transaction_key=transaction_key,
            defaults={
                "device": device,
                "employee_pin": record["pin"],
                "punch_time": timezone.make_aware(record["punch_time"], tz),
                "punch_state": record["state"],
                "verify_type": record["verify"],
                "raw_data": record["line"],
            },
        )
        if was_created:
            created += 1

    return received, created


def _handle_cdata_get(request, device, serial):
    """Registration: the device asks for its options."""
    if not device or not uses_full_protocol(serial):
        return _text("OK")

    options = dict(settings.ADMS_OPTIONS)
    if device.attlog_stamp:
        options["attlog_stamp"] = device.attlog_stamp
    if device.operlog_stamp:
        options["operlog_stamp"] = device.operlog_stamp

    device.registered_at = timezone.now()
    device.save(update_fields=["registered_at"])

    return _text(protocol.build_options_response(serial, options))


def _handle_cdata_post(request, device, serial, body):
    table = request.GET.get("table", "").upper()
    stamp = request.GET.get("Stamp", "")[:30]

    if not device:
        # Unknown or deactivated device: accept so it does not retry
        # forever, but store nothing beyond the request log.
        return _text("OK")

    if table == "ATTLOG":
        received, created = save_attlog(device, serial, body)
        fields = ["last_attlog_at"]
        device.last_attlog_at = timezone.now()
        if stamp:
            device.attlog_stamp = stamp
            fields.append("attlog_stamp")
        device.save(update_fields=fields)
        logger.info(
            "ATTLOG from %s: %s lines, %s new", serial, received, created
        )
        return _text(f"OK: {received}")

    if table in ("OPERLOG", "USERINFO", "USER"):
        saved = save_userinfo(device, body)
        save_fingerprints(device, body)
        if stamp:
            device.operlog_stamp = stamp
            device.save(update_fields=["operlog_stamp"])
        logger.info("%s from %s: %s users saved", table, serial, saved)
        return _text("OK")

    return _text("OK")


USER_QUERY_COMMAND = "DATA QUERY USERINFO"


def queue_user_sync(device):
    """Queue a full user-list upload unless one is already waiting."""
    if DeviceCommand.objects.filter(
        device=device, command=USER_QUERY_COMMAND, status__in=["PENDING", "SENT"],
        created_at__gte=timezone.now() - timedelta(minutes=10),
    ).exists():
        return None
    return DeviceCommand.objects.create(device=device, command=USER_QUERY_COMMAND)


def maybe_queue_user_resync(device):
    """
    If the device reports a different number of users than we hold, ask it
    for the full list (rate-limited by ADMS_USER_RESYNC_MINUTES).
    """
    minutes = getattr(settings, "ADMS_USER_RESYNC_MINUTES", 60)
    if not minutes or device.user_count is None:
        return
    if device.registered_users.count() == device.user_count:
        return
    if DeviceCommand.objects.filter(
        device=device,
        command=USER_QUERY_COMMAND,
        created_at__gte=timezone.now() - timedelta(minutes=minutes),
    ).exists():
        return
    queue_user_sync(device)


def sync_device_users(request):
    """POST: ask every enabled device to upload its full user list."""
    if request.method != "POST":
        return JsonResponse({"error": "Method not allowed"}, status=405)
    queued, skipped, automatic = [], [], []
    for device in BiometricDevice.objects.filter(is_active=True).order_by("name"):
        if device.protocol == BiometricDevice.HIKVISION:
            automatic.append(device.name)
            continue
        if not accepts_commands(device):
            skipped.append(device.name)
            continue
        queue_user_sync(device)
        queued.append(device.name)
    return JsonResponse({"queued": queued, "not_enabled": skipped, "automatic": automatic})


def _handle_getrequest(request, device, serial):
    if not device:
        return _text("OK")

    info = protocol.parse_info(request.GET.get("INFO", ""))
    if info:
        for key, value in info.items():
            setattr(device, key, value)
        device.info_updated_at = timezone.now()
        device.save(update_fields=[*info.keys(), "info_updated_at"])

    if not uses_full_protocol(serial):
        return _text("OK")

    maybe_queue_user_resync(device)

    pending = list(
        DeviceCommand.objects
        .select_for_update()
        .filter(device=device, status="PENDING")
        .order_by("created_at")[:10]
    )
    if not pending:
        return _text("OK")

    lines = []
    now = timezone.now()
    for command in pending:
        command.device_command_id = command.device_command_id or command.id
        lines.append(f"C:{command.device_command_id}:{command.command}")
        command.status = "SENT"
        command.sent_at = now
        # Device passwords are only kept until the command is sent.
        command.command = redact_command(command.command)
        command.save(
            update_fields=["device_command_id", "status", "sent_at", "command"]
        )
        DeviceUserChange.objects.filter(command=command, status="PENDING").update(
            status="SENT", updated_at=now
        )

    return _text("\n".join(lines) + "\n")


def _handle_devicecmd(request, device, body):
    if not device:
        return _text("OK")

    now = timezone.now()
    for result in protocol.parse_devicecmd_body(body):
        command = DeviceCommand.objects.filter(
            device=device, device_command_id=result["id"]
        ).first()
        if not command:
            continue
        command.return_code = result["return"]
        command.status = "SUCCESS" if result["return"] == "0" else "FAILED"
        command.completed_at = now
        command.save(update_fields=["return_code", "status", "completed_at"])
        apply_command_result(command)

    return _text("OK")


@csrf_exempt
def adms_receiver(request, endpoint=None):
    serial = (
        request.GET.get("SN")
        or request.POST.get("SN")
        or request.headers.get("SN", "")
    )[:100]

    device = None
    if serial:
        device = BiometricDevice.objects.filter(
            serial_number=serial,
            is_active=True,
            protocol=BiometricDevice.ICLOCK,
        ).first()

    body = request.body[:MAX_BODY_BYTES].decode("utf-8", errors="replace")
    endpoint = (endpoint or "").lower()

    with transaction.atomic():
        DeviceRequestLog.objects.create(
            device=device,
            serial_number=serial,
            remote_ip=request.META.get("REMOTE_ADDR"),
            method=request.method,
            path=request.path,
            query_string=request.META.get("QUERY_STRING", ""),
            content_type=request.content_type or "",
            raw_body=protocol.redact(body),
        )

        if device:
            device.last_seen = timezone.now()
            device.save(update_fields=["last_seen"])

        if endpoint == "cdata":
            if request.method == "POST":
                return _handle_cdata_post(request, device, serial, body)
            return _handle_cdata_get(request, device, serial)

        if endpoint == "getrequest":
            return _handle_getrequest(request, device, serial)

        if endpoint == "devicecmd":
            return _handle_devicecmd(request, device, body)

    return _text("OK")


def health(request):
    return JsonResponse({
        "status": "healthy",
        "application": "WiSilica Biometric Integration",
        "timezone": "Asia/Kolkata",
    })

def _iso(value):
    return timezone.localtime(value).isoformat() if value else None


def device_payload(device, now=None):
    now = now or timezone.now()
    return {
        "id": device.id,
        "name": device.name,
        "serial_number": "" if device.serial_pending else device.serial_number,
        "ip_address": device.ip_address,
        "port": device.port,
        "is_active": device.is_active,
        "is_online": is_device_online(device, now),
        "last_seen": _iso(device.last_seen),
        "created_at": _iso(device.created_at),
        "firmware_version": device.firmware_version,
        "user_count": device.user_count,
        "fingerprint_count": device.fingerprint_count,
        "attendance_count": device.attendance_count,
        "info_updated_at": _iso(device.info_updated_at),
        "registered_at": _iso(device.registered_at),
        "last_attlog_at": _iso(device.last_attlog_at),
        "protocol": device.protocol,
        "purpose": device.purpose,
        "door_only_from": (
            timezone.localdate(device.door_only_from).isoformat()
            if device.door_only_from else None
        ),
        "serial_pending": device.serial_pending,
        "last_error": device.last_error,
        "full_protocol": accepts_commands(device),
    }


def dashboard_api(request):
    if request.method != "GET":
        return JsonResponse({"error": "Method not allowed"}, status=405)

    now = timezone.now()

    devices = BiometricDevice.objects.all().order_by("name")

    device_data = [device_payload(device, now) for device in devices]
    online_count = sum(1 for item in device_data if item["is_online"])

    attendance = (
        AttendancePunch.objects.attendance()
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

    local_now = timezone.localtime(now)
    day_start = local_now.replace(hour=0, minute=0, second=0, microsecond=0)
    today_punches = AttendancePunch.objects.attendance().filter(
        punch_time__gte=day_start,
        punch_time__lt=day_start + timedelta(days=1),
    )

    return JsonResponse({
        "generated_at": timezone.localtime(now).isoformat(),
        "statistics": {
            "registered_devices": devices.count(),
            "active_devices": devices.filter(is_active=True).count(),
            "online_devices": online_count,
            "attendance_records": AttendancePunch.objects.attendance().count(),
            "punches_today": today_punches.count(),
            "present_today": (
                today_punches.values("employee_pin").distinct().count()
            ),
            "unique_employee_pins": (
                AttendancePunch.objects.attendance()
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

    now = timezone.now()
    device_data = [device_payload(device, now) for device in devices]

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

    communications = []
    for log in logs:
        communications.append({
            "id": log.id,
            "method": log.method,
            "path": log.path,
            "remote_ip": log.remote_ip,
            "received_at": timezone.localtime(log.received_at).isoformat(),
        })

    commands = [
        {
            "id": command.id,
            "command": redact_command(command.command),
            "status": command.status,
            "return_code": command.return_code,
            "created_at": _iso(command.created_at),
            "sent_at": _iso(command.sent_at),
            "completed_at": _iso(command.completed_at),
        }
        for command in device.commands.order_by("-created_at")[:20]
    ]

    return JsonResponse({
        "device": device_payload(device),
        "commands": commands,
        "allowed_commands": protocol.ALLOWED_COMMANDS,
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

    if request.GET.get("mapping", "").strip().lower() == "unmapped":
        mapped = set(
            EmployeePinMapping.objects
            .exclude(status="REJECTED")
            .values_list("device_id", "device_pin")
        )
        mapped_ids = [
            user_id
            for user_id, device_id, pin in users.values_list("id", "device_id", "pin")
            if (device_id, pin) in mapped
        ]
        users = users.exclude(id__in=mapped_ids)

    total = users.count()
    users = list(users.order_by("device__name", "pin")[:500])

    mappings = {
        (m.device_id, m.device_pin): m
        for m in EmployeePinMapping.objects.filter(
            device_id__in={u.device_id for u in users},
            device_pin__in={u.pin for u in users},
        )
    }

    results = []
    for user in users:
        mapping = mappings.get((user.device_id, user.pin))
        results.append({
            "mapping_id": mapping.id if mapping else None,
            "employee_code": mapping.employee_code if mapping else "",
            "mapping_status": mapping.status if mapping else "",
            "id": user.id,
            "device_id": user.device_id,
            "device_name": user.device.name,
            "can_edit": user.device.protocol == BiometricDevice.ICLOCK,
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



def queue_device_command(request, device_id):
    """Queue one of the allowed commands for a device (Administrator only)."""
    import json

    from django.shortcuts import get_object_or_404

    if request.method != "POST":
        return JsonResponse({"error": "Method not allowed"}, status=405)

    device = get_object_or_404(BiometricDevice, id=device_id)

    try:
        data = json.loads(request.body or "{}")
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JsonResponse({"error": "Invalid request"}, status=400)

    command_text = str(data.get("command", "")).strip().upper()
    if command_text not in protocol.ALLOWED_COMMANDS:
        return JsonResponse(
            {
                "error": "Command not allowed",
                "allowed_commands": list(protocol.ALLOWED_COMMANDS),
            },
            status=400,
        )

    if device.protocol != BiometricDevice.ICLOCK:
        return JsonResponse(
            {"error": "This terminal does not take commands from the console."},
            status=409,
        )

    if not accepts_commands(device):
        return JsonResponse(
            {
                "error": (
                    "This device is not enabled for commands. Add its serial "
                    "number to ADMS_FULL_PROTOCOL_SERIALS first."
                )
            },
            status=409,
        )

    command = DeviceCommand.objects.create(device=device, command=command_text)
    return JsonResponse(
        {
            "id": command.id,
            "command": command.command,
            "status": command.status,
            "created_at": _iso(command.created_at),
        },
        status=201,
    )



# ---------------------------------------------------------------------------
# Employee code editing (Administrator and HR)
# ---------------------------------------------------------------------------

def _json_body(request):
    import json

    try:
        data = json.loads(request.body or "{}")
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _mapping_payload(mapping):
    return {
        "id": mapping.id,
        "employee_code": mapping.employee_code,
        "device_id": mapping.device_id,
        "device_name": mapping.device.name,
        "device_pin": mapping.device_pin,
        "status": mapping.status,
        "verified_at": _iso(mapping.verified_at),
        "notes": mapping.notes,
    }


def set_employee_code(device, pin, code, user, note=""):
    """
    Create or update the mapping for one device PIN.
    Returns (mapping, error_message).
    """
    code = (code or "").strip()[:100]
    pin = (pin or "").strip()[:100]
    if not code or not pin:
        return None, "Device PIN and employee code are required."

    clash = (
        EmployeePinMapping.objects
        .filter(device=device, employee_code=code)
        .exclude(device_pin=pin)
        .first()
    )
    if clash:
        return None, (
            f"Employee code {code} is already used for PIN {clash.device_pin} "
            f"on {device.name}."
        )

    stamp = timezone.localtime().strftime("%Y-%m-%d %H:%M")
    audit = f"{note or 'Set'} by {user.get_username()} on {stamp}"

    mapping, _ = EmployeePinMapping.objects.update_or_create(
        device=device,
        device_pin=pin,
        defaults={
            "employee_code": code,
            "status": "VERIFIED",
            "verified_at": timezone.now(),
            "notes": audit,
        },
    )
    return mapping, None


def save_employee_mapping(request):
    """
    POST {"device_id": 1 | "all", "device_pin": "174", "employee_code": "WiINCDC174"}

    device_id "all" applies the code to every device that has this PIN
    registered (or every active device if the PIN is not registered yet).
    """
    if request.method != "POST":
        return JsonResponse({"error": "Method not allowed"}, status=405)

    data = _json_body(request)
    if data is None:
        return JsonResponse({"error": "Invalid request"}, status=400)

    pin = str(data.get("device_pin", "")).strip()
    code = str(data.get("employee_code", "")).strip()
    device_id = data.get("device_id")

    if device_id in (None, "", "all"):
        device_ids = set(
            DeviceUser.objects.filter(pin=pin).values_list("device_id", flat=True)
        ) or set(BiometricDevice.objects.filter(is_active=True).values_list("id", flat=True))
        devices = list(BiometricDevice.objects.filter(id__in=device_ids))
    else:
        try:
            devices = [BiometricDevice.objects.get(id=int(device_id))]
        except (ValueError, TypeError, BiometricDevice.DoesNotExist):
            return JsonResponse({"error": "Unknown device"}, status=400)

    saved, errors = [], []
    with transaction.atomic():
        for device in devices:
            mapping, error = set_employee_code(device, pin, code, request.user)
            if error:
                errors.append(error)
            else:
                saved.append(_mapping_payload(mapping))
        if errors:
            transaction.set_rollback(True)
            return JsonResponse({"error": " ".join(errors)}, status=409)

    return JsonResponse({"saved": saved})


def use_pin_as_employee_code(request):
    """
    POST {"items": [{"device_id": 1, "device_pin": "WiINCDC275"}, ...]}
      or {"all_unmapped": true, "device_id": 1 (optional)}

    Sets employee code = device PIN. Existing mappings are left alone when
    all_unmapped is used.
    """
    if request.method != "POST":
        return JsonResponse({"error": "Method not allowed"}, status=405)

    data = _json_body(request)
    if data is None:
        return JsonResponse({"error": "Invalid request"}, status=400)

    users = DeviceUser.objects.select_related("device")
    if data.get("all_unmapped"):
        if data.get("device_id") not in (None, "", "all"):
            try:
                users = users.filter(device_id=int(data["device_id"]))
            except (ValueError, TypeError):
                return JsonResponse({"error": "Invalid device_id"}, status=400)
        existing = set(
            EmployeePinMapping.objects.values_list("device_id", "device_pin")
        )
        targets = [u for u in users if (u.device_id, u.pin) not in existing]
    else:
        items = data.get("items") or []
        if not isinstance(items, list) or len(items) > 1000:
            return JsonResponse({"error": "Invalid items"}, status=400)
        wanted = set()
        for item in items:
            try:
                wanted.add((int(item["device_id"]), str(item["device_pin"])))
            except (KeyError, TypeError, ValueError):
                return JsonResponse({"error": "Invalid items"}, status=400)
        targets = [u for u in users if (u.device_id, u.pin) in wanted]

    created, skipped = 0, []
    with transaction.atomic():
        for user in targets:
            _, error = set_employee_code(
                user.device, user.pin, user.pin, request.user, "Copied from device PIN"
            )
            if error:
                skipped.append({"device_pin": user.pin, "reason": error})
            else:
                created += 1

    return JsonResponse({"updated": created, "skipped": skipped})


def delete_employee_mapping(request, mapping_id):
    if request.method != "POST":
        return JsonResponse({"error": "Method not allowed"}, status=405)

    deleted, _ = EmployeePinMapping.objects.filter(id=mapping_id).delete()
    if not deleted:
        return JsonResponse({"error": "Mapping not found"}, status=404)
    return JsonResponse({"deleted": mapping_id})
