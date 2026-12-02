import re

from .models import DeviceUser, FingerprintTemplate


# Recognised fields in an X990 USER record.
USER_FIELDS = (
    "PIN",
    "Name",
    "Pri",
    "Privilege",
    "Passwd",
    "Card",
    "Grp",
    "TZ",
)


def parse_userinfo_line(line):
    """
    Parse a USER record while deliberately excluding Passwd.
    Supports records such as:
    USER PIN=1005 Name=John Smith Pri=0 Passwd=123 Card=12345
    """

    line = line.strip()

    if not line.upper().startswith("USER "):
        return None

    pattern = (
        r"(?<!\S)("
        + "|".join(USER_FIELDS)
        + r")="
    )

    matches = list(re.finditer(pattern, line, flags=re.IGNORECASE))

    if not matches:
        return None

    values = {}

    for index, match in enumerate(matches):
        key = match.group(1).lower()
        start = match.end()
        end = (
            matches[index + 1].start()
            if index + 1 < len(matches)
            else len(line)
        )
        values[key] = line[start:end].strip()

    pin = values.get("pin", "").strip()

    if not pin:
        return None

    # Never retain the device password.
    return {
        "pin": pin,
        "name": values.get("name", ""),
        "privilege": (
            values.get("pri")
            or values.get("privilege")
            or ""
        ),
        "card_number": values.get("card", ""),
    }


def save_userinfo(device, body):
    """
    Save basic user information only.
    Raw records and passwords are deliberately not stored.
    """

    saved = 0

    for line in body.splitlines():
        parsed = parse_userinfo_line(line)

        if not parsed:
            continue

        DeviceUser.objects.update_or_create(
            device=device,
            pin=parsed["pin"],
            defaults={
                "name": parsed["name"],
                "privilege": parsed["privilege"],
                "card_number": parsed["card_number"],
                "raw_data": "",
            },
        )

        saved += 1

    return saved


_FP_FIELD = re.compile(r"(?<!\S)(PIN|FID|Size|Valid|TMP)=([^\t]*)", re.IGNORECASE)


def parse_fingerprint_line(line):
    """Parse 'FP PIN=1\tFID=6\tSize=1184\tValid=1\tTMP=...'."""
    line = line.strip()
    if not line.upper().startswith("FP "):
        return None
    values = {k.lower(): v.strip() for k, v in _FP_FIELD.findall(line)}
    try:
        finger_id = int(values.get("fid", ""))
    except ValueError:
        return None
    if not values.get("pin") or not values.get("tmp"):
        return None
    try:
        size = int(values.get("size") or 0)
    except ValueError:
        size = 0
    return {
        "pin": values["pin"][:100],
        "finger_id": finger_id,
        "size": size,
        "valid": (values.get("valid") or "1")[:10],
        "template": values["tmp"],
    }


def save_fingerprints(device, body):
    saved = 0
    for line in body.splitlines():
        parsed = parse_fingerprint_line(line)
        if not parsed:
            continue
        FingerprintTemplate.objects.update_or_create(
            device=device,
            pin=parsed["pin"],
            finger_id=parsed["finger_id"],
            defaults={
                "size": parsed["size"],
                "valid": parsed["valid"],
                "template": parsed["template"],
            },
        )
        saved += 1
    return saved
