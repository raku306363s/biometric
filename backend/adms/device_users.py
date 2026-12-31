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

from .models import (
    AttendancePunch,
    BiometricDevice,
    DeviceCommand,
    DeviceUser,
    DeviceUserChange,
    EmployeePinMapping,
    FingerprintTemplate,
)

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


def build_fingerprint_command(pin, template, style=None):
    style = style or command_style()
    fields = (
        f"PIN={pin}\tFID={template.finger_id}\tSize={template.size}"
        f"\tValid={template.valid}\tTMP={template.template}"
    )
    if style == "legacy":
        return f"DATA FP {fields}"
    return f"DATA UPDATE FINGERTMP {fields}"


def redact_command(text):
    text = re.sub(r"Passwd=[^\t]*", "Passwd=***", text)
    return re.sub(r"TMP=[^\t]*", "TMP=…", text)


def _target_devices(device_id, pin=None):
    if device_id in (None, "", "all"):
        devices = BiometricDevice.objects.filter(is_active=True).order_by("name")
        if pin is not None:
            # For deletes, only devices that actually hold this PIN.
            holding = set(
                DeviceUser.objects.filter(pin=pin).values_list("device_id", flat=True)
            )
            devices = devices.filter(id__in=holding)
        from .views import accepts_commands

        # "All" means every device that accepts commands.
        return [d for d in devices if accepts_commands(d)]
    try:
        return [BiometricDevice.objects.get(id=int(device_id))]
    except (ValueError, TypeError, BiometricDevice.DoesNotExist) as exc:
        raise UserChangeError("Unknown device.") from exc


def _check_enabled(devices):
    from .views import accepts_commands

    if any(d.protocol != BiometricDevice.ICLOCK for d in devices):
        raise UserChangeError(
            "Users of the entrance terminal are managed on the terminal or its "
            "web page. The list here follows it automatically."
        )
    disabled = [d.name for d in devices if not accepts_commands(d)]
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
        "new_pin": change.new_pin,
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


def _release_followups(command):
    followups = DeviceCommand.objects.filter(parent=command, status="WAITING")
    if command.status == "SUCCESS":
        followups.update(status="PENDING")
    else:
        followups.update(status="FAILED", return_code="skipped")
        for followup in DeviceCommand.objects.filter(parent=command, return_code="skipped"):
            _release_followups(followup)


def relink_pin(device, old_pin, new_pin):
    """Move past attendance and the employee code from old_pin to new_pin."""
    punches = AttendancePunch.objects.filter(device=device, employee_pin=old_pin).update(
        employee_pin=new_pin
    )
    mapping = EmployeePinMapping.objects.filter(device=device, device_pin=old_pin).first()
    if mapping and not EmployeePinMapping.objects.filter(
        device=device, device_pin=new_pin
    ).exists():
        mapping.device_pin = new_pin
        mapping.notes = (mapping.notes + f" · PIN changed from {old_pin}").strip(" ·")
        mapping.save(update_fields=["device_pin", "notes"])
    FingerprintTemplate.objects.filter(device=device, pin=old_pin).exclude(
        finger_id__in=FingerprintTemplate.objects.filter(
            device=device, pin=new_pin
        ).values("finger_id")
    ).update(pin=new_pin)
    return punches


def apply_command_result(command):
    """Called when a device reports the result of a command."""
    _release_followups(command)

    change = getattr(command, "user_change", None)
    if change is None:
        _apply_followup_result(command)
        return

    if command.status != "SUCCESS":
        change.status = "FAILED"
        change.result_message = f"Device returned {command.return_code or 'an error'}"
        if change.action == "PIN":
            change.result_message += ". Nothing was changed; the old PIN still works."
        change.save(update_fields=["status", "result_message", "updated_at"])
        return

    if change.action == "DELETE":
        DeviceUser.objects.filter(device=change.device, pin=change.pin).delete()
        FingerprintTemplate.objects.filter(device=change.device, pin=change.pin).delete()
        change.result_message = "Deleted from the device"
    else:
        target_pin = change.new_pin if change.action == "PIN" else change.pin
        DeviceUser.objects.update_or_create(
            device=change.device,
            pin=target_pin,
            defaults={
                "name": change.new_name,
                "card_number": change.new_card_number,
                "privilege": change.new_privilege,
                "raw_data": "",
            },
        )
        change.result_message = "Saved on the device"
        if change.action == "PIN":
            moved = relink_pin(change.device, change.pin, change.new_pin)
            change.result_message = (
                f"New PIN {change.new_pin} saved; {moved} past punches moved to it"
            )
            if DeviceCommand.objects.filter(parent=command).exists():
                change.result_message += f". Removing old PIN {change.pin}…"

    change.status = "ACKNOWLEDGED"
    change.verified_at = timezone.now()
    change.save(update_fields=["status", "result_message", "verified_at", "updated_at"])


def _root_change(command):
    seen = 0
    while command.parent_id and seen < 50:
        command = command.parent
        seen += 1
    return getattr(command, "user_change", None)


def _apply_followup_result(command):
    """Results of fingerprint copies and the old-PIN delete of a PIN change."""
    change = _root_change(command)
    if change is None or change.action != "PIN":
        return

    text = command.command
    if "DEL_USER" in text or "DELETE USERINFO" in text:
        if command.status == "SUCCESS":
            DeviceUser.objects.filter(device=change.device, pin=change.pin).delete()
            note = f"Old PIN {change.pin} removed from the device"
        else:
            note = f"Old PIN {change.pin} could not be removed; delete it on the device"
        message = change.result_message.replace(f". Removing old PIN {change.pin}…", "")
        change.result_message = f"{message}. {note}"[:255]
        change.save(update_fields=["result_message", "updated_at"])
    elif command.status != "SUCCESS" and "could not be copied" not in change.result_message:
        message = change.result_message.replace(f". Removing old PIN {change.pin}…", "")
        change.result_message = (
            f"{message}. A fingerprint could not be copied, so old PIN "
            f"{change.pin} was kept on the device"
        )[:255]
        change.save(update_fields=["result_message", "updated_at"])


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
    """
    One user:   {"device_id": 1 | "all", "pin": "1011", "confirm_pin": "1011"}
    Many users: {"items": [{"device_id": 1, "pin": "1011"}, ...],
                 "confirm": "DELETE 2"}
    """
    if request.method != "POST":
        return JsonResponse({"error": "Method not allowed"}, status=405)
    data = _json(request)
    if data is None:
        return JsonResponse({"error": "Invalid request"}, status=400)

    from .views import accepts_commands

    if "items" in data:
        items = data.get("items")
        if not isinstance(items, list) or not items or len(items) > 500:
            return JsonResponse({"error": "Select between 1 and 500 users."}, status=400)
        if str(data.get("confirm", "")).strip().upper() != f"DELETE {len(items)}":
            return JsonResponse(
                {"error": f"Type DELETE {len(items)} to confirm."}, status=400
            )
        targets = []
        for item in items:
            try:
                device = BiometricDevice.objects.get(id=int(item["device_id"]))
                pin = str(item["pin"]).strip()
            except (KeyError, TypeError, ValueError, BiometricDevice.DoesNotExist):
                return JsonResponse({"error": "Invalid selection."}, status=400)
            if not PIN_RE.match(pin):
                return JsonResponse({"error": f"Invalid PIN {pin}."}, status=400)
            if not accepts_commands(device):
                return JsonResponse(
                    {"error": f"Commands are not enabled for {device.name}."}, status=400
                )
            targets.append((device, pin))
    else:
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
        targets = [(device, pin) for device in devices]

    with transaction.atomic():
        changes = [queue_delete(device, pin, request.user) for device, pin in dict.fromkeys(targets)]

    return JsonResponse(
        {"changes": [_change_payload(change) for change in changes]}, status=201
    )


def change_device_user_pin(request):
    """
    POST {"device_id": 1 | "all", "old_pin", "new_pin", "name", "privilege",
          "card_number", "password", "delete_old": true}

    The device cannot rename a PIN, so this:
      1. creates the user under the new PIN,
      2. copies the fingerprints the server holds for the old PIN,
      3. deletes the old PIN (only if step 1 succeeded, and if delete_old).
    Past attendance and the employee code move to the new PIN once step 1
    succeeds.
    """
    if request.method != "POST":
        return JsonResponse({"error": "Method not allowed"}, status=405)
    data = _json(request)
    if data is None:
        return JsonResponse({"error": "Invalid request"}, status=400)

    old_pin = str(data.get("old_pin", "")).strip()
    try:
        user = validate_user({**data, "pin": data.get("new_pin", "")})
        if not PIN_RE.match(old_pin):
            raise UserChangeError("Invalid current PIN.")
        if user["pin"] == old_pin:
            raise UserChangeError("The new PIN is the same as the current one.")
        devices = _target_devices(data.get("device_id"), pin=old_pin)
        if not devices:
            raise UserChangeError("No device enabled for commands holds this PIN.")
        _check_enabled(devices)
        taken = [
            d.name for d in devices
            if DeviceUser.objects.filter(device=d, pin=user["pin"]).exists()
        ]
        if taken:
            raise UserChangeError(
                f"PIN {user['pin']} is already used on {', '.join(taken)}."
            )
    except UserChangeError as exc:
        return JsonResponse({"error": str(exc)}, status=400)

    delete_old = bool(data.get("delete_old", True))
    changes = []
    with transaction.atomic():
        for device in devices:
            existing = DeviceUser.objects.filter(device=device, pin=old_pin).first()
            create = DeviceCommand.objects.create(
                device=device, command=build_update_command(user)
            )
            previous = create
            templates = list(
                FingerprintTemplate.objects.filter(device=device, pin=old_pin)
                .order_by("finger_id")
            )
            for template in templates:
                previous = DeviceCommand.objects.create(
                    device=device,
                    command=build_fingerprint_command(user["pin"], template),
                    status="WAITING",
                    parent=previous,
                )
            if delete_old:
                # Chained after the fingerprint copies so the old record
                # stays until everything before it has succeeded.
                DeviceCommand.objects.create(
                    device=device,
                    command=build_delete_command(old_pin),
                    status="WAITING",
                    parent=previous,
                )
            changes.append(DeviceUserChange.objects.create(
                device=device,
                device_user=existing,
                pin=old_pin,
                new_pin=user["pin"],
                action="PIN",
                old_name=existing.name if existing else "",
                old_card_number=existing.card_number if existing else "",
                old_privilege=existing.privilege if existing else "",
                new_name=user["name"],
                new_card_number=user["card_number"],
                new_privilege=user["privilege"],
                password_changed=bool(user["password"]),
                requested_by=request.user,
                command=create,
                result_message=(
                    f"{len(templates)} fingerprint(s) will be copied"
                    if templates else
                    "No fingerprints stored on the server: re-enrol on the device"
                ),
            ))

    return JsonResponse(
        {"changes": [_change_payload(change) for change in changes]}, status=201
    )


def fingerprint_counts_api(request):
    """GET ?pin=... -> fingerprints stored on the server per device."""
    if request.method != "GET":
        return JsonResponse({"error": "Method not allowed"}, status=405)
    pin = request.GET.get("pin", "").strip()
    counts = {}
    for device_id in FingerprintTemplate.objects.filter(pin=pin).values_list("device_id", flat=True):
        counts[str(device_id)] = counts.get(str(device_id), 0) + 1
    return JsonResponse({"pin": pin, "counts": counts})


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
        _release_followups(change.command)
        change.status = "FAILED"
        change.result_message = f"Cancelled by {request.user.get_username()}"
        change.save(update_fields=["status", "result_message", "updated_at"])

    return JsonResponse({"cancelled": change_id})
