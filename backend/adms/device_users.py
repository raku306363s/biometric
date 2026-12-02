"""
Add, edit and delete users on the biometric devices from the web console.

Changes are queued as DeviceCommand rows and delivered the next time the
device polls /iclock/getrequest. Each change is tracked in DeviceUserChange
until the device reports the result on /iclock/devicecmd; only then is the
local DeviceUser list updated.

Two command styles exist:
  legacy  (Push 2.x, e.g. the X990's 2.0.3 firmware)
          DATA USER PIN=..\tName=..\tPri=..\tPasswd=..\tCard=..
          DATA DEL_USER PIN=..
  new     (newer ADMS firmware)
          DATA UPDATE USERINFO PIN=..\tName=..\tPri=..\tPasswd=..\tCard=..
          DATA DELETE USERINFO PIN=..
Pick one with ADMS_USER_COMMAND_STYLE. If a device answers with a non-zero
return code, the change is marked FAILED and the other style can be tried.
"""

import re

from django.conf import settings
from django.db import transaction
from django.http import JsonResponse
from django.utils import timezone

from .models import BiometricDevice, DeviceCommand, DeviceUser, DeviceUserChange

PRIVILEGES = {
    "0": "User",
    "2": "Enroller",
    "6": "Manager",
    "14": "Administrator",
}

PIN_RE = re.compile(r"^[A-Za-z0-9]{1,24}$")
PASSWORD_RE = re.compile(r"^[0-9]{1,8}$")
CARD_RE = re.compile(r"^[0-9]{0,20}$")


class UserChangeError(ValueError):
    pass


def command_style():
    style = getattr(settings, "ADMS_USER_COMMAND_STYLE", "legacy").lower()
    return "new" if style == "new" else "legacy"


def _clean_name(value):
    value = str(value or "").replace("\t", " ").replace("\r", " ").replace("\n", " ")
    return " ".join(value.split())[:24]


def validate_user(data, require_pin=True):
    pin = str(data.get("pin", "")).strip()
    if require_pin and not PIN_RE.match(pin):
        raise UserChangeError("PIN must be 1 to 24 letters or digits.")

    name = _clean_name(data.get("name", ""))

    privilege = str(data.get("privilege", "0")).strip() or "0"
    if privilege not in PRIVILEGES:
        raise UserChangeError("Unknown privilege.")

    card = str(data.get("card_number", "") or "").strip()
    if not CARD_RE.match(card):
        raise UserChangeError("Card number must be digits only (up to 20).")

    password = str(data.get("password", "") or "").strip()
    if password and not PASSWORD_RE.match(password):
        raise UserChangeError("Device password must be 1 to 8 digits.")

    return {
        "pin": pin,
        "name": name,
        "privilege": privilege,
        "card_number": card,
        "password": password,
    }


def build_update_command(user, style=None):
    style = style or command_style()
    fields = [
        f"PIN={user['pin']}",
        f"Name={user['name']}",
        f"Pri={user['privilege']}",
    ]
    # Only send a password when one was typed, so editing a name does not
    # wipe the user's existing device password.
    if user.get("password"):
        fields.append(f"Passwd={user['password']}")
    fields.append(f"Card={user['card_number']}")
    if style == "legacy":
        fields.append("Grp=1")
        return "DATA USER " + "\t".join(fields)
    return "DATA UPDATE USERINFO " + "\t".join(fields)


def build_delete_command(pin, style=None):
    style = style or command_style()
    if style == "legacy":
        return f"DATA DEL_USER PIN={pin}"
    return f"DATA DELETE USERINFO PIN={pin}"


def redact_command(text):
    return re.sub(r"Passwd=[^\t]*", "Passwd=***", text)


def _target_devices(device_id, pin=None):
    if device_id in (None, "", "all"):
        devices = BiometricDevice.objects.filter(is_active=True).order_by("name")
        if pin is not None:
            # For deletes, only devices that actually hold this PIN.
            holding = set(
                DeviceUser.objects.filter(pin=pin).values_list("device_id", flat=True)
            )
            devices = devices.filter(id__in=holding)
        from .views import uses_full_protocol

        # "All" means every device that accepts commands.
        return [d for d in devices if uses_full_protocol(d.serial_number)]
    try:
        return [BiometricDevice.objects.get(id=int(device_id))]
    except (ValueError, TypeError, BiometricDevice.DoesNotExist) as exc:
        raise UserChangeError("Unknown device.") from exc


def _check_enabled(devices):
    from .views import uses_full_protocol

    disabled = [d.name for d in devices if not uses_full_protocol(d.serial_number)]
    if disabled:
        raise UserChangeError(
            "Commands are not enabled for: " + ", ".join(disabled)
            + ". Add the serial number to ADMS_FULL_PROTOCOL_SERIALS first."
        )


def _change_payload(change):
    from .views import _iso

    command = change.command
    return {
        "id": change.id,
        "device_id": change.device_id,
        "device_name": change.device.name,
        "pin": change.pin,
        "action": change.action,
        "old_name": change.old_name,
        "new_name": change.new_name,
        "old_card_number": change.old_card_number,
        "new_card_number": change.new_card_number,
        "old_privilege": change.old_privilege,
        "new_privilege": change.new_privilege,
        "password_changed": change.password_changed,
        "status": change.status,
        "result_message": change.result_message,
        "requested_by": change.requested_by.get_username(),
        "command": redact_command(command.command) if command else "",
        "command_status": command.status if command else "",
        "return_code": command.return_code if command else "",
        "created_at": _iso(change.created_at),
        "updated_at": _iso(change.updated_at),
    }


def queue_update(device, user, requested_by):
    existing = DeviceUser.objects.filter(device=device, pin=user["pin"]).first()
    command = DeviceCommand.objects.create(
        device=device, command=build_update_command(user)
    )
    return DeviceUserChange.objects.create(
        device=device,
        device_user=existing,
        pin=user["pin"],
        action="UPDATE",
        old_name=existing.name if existing else "",
        old_card_number=existing.card_number if existing else "",
        old_privilege=existing.privilege if existing else "",
        new_name=user["name"],
        new_card_number=user["card_number"],
        new_privilege=user["privilege"],
        password_changed=bool(user["password"]),
        requested_by=requested_by,
        command=command,
    )


def queue_delete(device, pin, requested_by):
    existing = DeviceUser.objects.filter(device=device, pin=pin).first()
    command = DeviceCommand.objects.create(
        device=device, command=build_delete_command(pin)
    )
    return DeviceUserChange.objects.create(
        device=device,
        device_user=existing,
        pin=pin,
        action="DELETE",
        old_name=existing.name if existing else "",
        old_card_number=existing.card_number if existing else "",
        old_privilege=existing.privilege if existing else "",
        requested_by=requested_by,
        command=command,
    )


def apply_command_result(command):
    """Called when a device reports the result of a command."""
    change = getattr(command, "user_change", None)
    if change is None:
        return

    if command.status != "SUCCESS":
        change.status = "FAILED"
        change.result_message = f"Device returned {command.return_code or 'an error'}"
        change.save(update_fields=["status", "result_message", "updated_at"])
        return

    if change.action == "DELETE":
        DeviceUser.objects.filter(device=change.device, pin=change.pin).delete()
        change.result_message = "Deleted from the device"
    else:
        DeviceUser.objects.update_or_create(
            device=change.device,
            pin=change.pin,
            defaults={
                "name": change.new_name,
                "card_number": change.new_card_number,
                "privilege": change.new_privilege,
                "raw_data": "",
            },
        )
        change.result_message = "Saved on the device"

    change.status = "ACKNOWLEDGED"
    change.verified_at = timezone.now()
    change.save(update_fields=["status", "result_message", "verified_at", "updated_at"])


# ---------------------------------------------------------------------------
# Views (Administrator only, wired in urls.py)
# ---------------------------------------------------------------------------

def _json(request):
    import json

    try:
        data = json.loads(request.body or "{}")
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None
    return data if isinstance(data, dict) else None


def save_device_user(request):
    """POST {"device_id": 1 | "all", "pin", "name", "privilege", "card_number", "password"}"""
    if request.method != "POST":
        return JsonResponse({"error": "Method not allowed"}, status=405)
    data = _json(request)
    if data is None:
        return JsonResponse({"error": "Invalid request"}, status=400)

    try:
        user = validate_user(data)
        devices = _target_devices(data.get("device_id"))
        if not devices:
            raise UserChangeError("No device is enabled for commands yet.")
        _check_enabled(devices)
    except UserChangeError as exc:
        return JsonResponse({"error": str(exc)}, status=400)

    with transaction.atomic():
        changes = [queue_update(device, user, request.user) for device in devices]

    return JsonResponse(
        {"changes": [_change_payload(change) for change in changes]}, status=201
    )


def delete_device_user(request):
    """POST {"device_id": 1 | "all", "pin": "1011", "confirm_pin": "1011"}"""
    if request.method != "POST":
        return JsonResponse({"error": "Method not allowed"}, status=405)
    data = _json(request)
    if data is None:
        return JsonResponse({"error": "Invalid request"}, status=400)

    pin = str(data.get("pin", "")).strip()
    if not PIN_RE.match(pin):
        return JsonResponse({"error": "Invalid PIN."}, status=400)
    if str(data.get("confirm_pin", "")).strip() != pin:
        return JsonResponse(
            {"error": "Type the PIN again to confirm the delete."}, status=400
        )

    try:
        devices = _target_devices(data.get("device_id"), pin=pin)
        if not devices:
            raise UserChangeError("No device enabled for commands holds this PIN.")
        _check_enabled(devices)
    except UserChangeError as exc:
        return JsonResponse({"error": str(exc)}, status=400)

    with transaction.atomic():
        changes = [queue_delete(device, pin, request.user) for device in devices]

    return JsonResponse(
        {"changes": [_change_payload(change) for change in changes]}, status=201
    )


def device_user_changes_api(request):
    if request.method != "GET":
        return JsonResponse({"error": "Method not allowed"}, status=405)

    changes = DeviceUserChange.objects.select_related(
        "device", "command", "requested_by"
    ).order_by("-created_at")

    pin = request.GET.get("pin", "").strip()
    if pin:
        changes = changes.filter(pin=pin)

    return JsonResponse({
        "style": command_style(),
        "privileges": PRIVILEGES,
        "changes": [_change_payload(change) for change in changes[:100]],
    })


def cancel_device_user_change(request, change_id):
    """Cancel a change the device has not picked up yet."""
    if request.method != "POST":
        return JsonResponse({"error": "Method not allowed"}, status=405)

    with transaction.atomic():
        change = (
            DeviceUserChange.objects.select_for_update()
            .select_related("command")
            .filter(id=change_id)
            .first()
        )
        if not change:
            return JsonResponse({"error": "Change not found"}, status=404)
        if not change.command or change.command.status != "PENDING":
            return JsonResponse(
                {"error": "Already sent to the device, it can no longer be cancelled."},
                status=409,
            )
        change.command.status = "FAILED"
        change.command.return_code = "cancelled"
        change.command.command = redact_command(change.command.command)
        change.command.save(update_fields=["status", "return_code", "command"])
        change.status = "FAILED"
        change.result_message = f"Cancelled by {request.user.get_username()}"
        change.save(update_fields=["status", "result_message", "updated_at"])

    return JsonResponse({"cancelled": change_id})
