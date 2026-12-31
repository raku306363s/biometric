"""
Door log: who was let in and what the door did, newest first.

People come from the punches of every device. Door events (lock, exit
button, opened, closed, forced, held open) come from the Hikvision terminal.
"""

from django.http import JsonResponse
from django.utils import timezone

from . import protocol
from .models import AttendancePunch, BiometricDevice, DoorEvent
from .reports import Directory, ReportError, _bounds, parse_filters

MAX_PAGE = 100
ALERTS = ("FORCED", "HELD_OPEN")


def door_states():
    """Last known position of each door, from its door sensor."""
    states = []
    for device in BiometricDevice.objects.filter(is_active=True).order_by("name"):
        last = (
            device.door_events.filter(event__in=DoorEvent.SENSOR_EVENTS)
            .order_by("-happened_at", "-id").first()
        )
        states.append({
            "device_id": device.id,
            "device_name": device.name,
            # None: no door sensor event has ever arrived.
            "state": last.event if last else None,
            "since": timezone.localtime(last.happened_at).isoformat() if last else None,
        })
    return states


def door_log_api(request):
    """GET ?start=&end=[&device_id=][&events=door][&page=][&page_size=]"""
    if request.method != "GET":
        return JsonResponse({"error": "Method not allowed"}, status=405)
    try:
        filters = parse_filters(request.GET)
        page = min(max(int(request.GET.get("page", "1")), 1), MAX_PAGE)
        page_size = min(max(int(request.GET.get("page_size", "100")), 1), 200)
    except ReportError as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    except ValueError:
        return JsonResponse({"error": "Invalid page"}, status=400)

    start, end = _bounds(filters)
    doors = DoorEvent.objects.filter(happened_at__gte=start, happened_at__lt=end)
    people = AttendancePunch.objects.filter(punch_time__gte=start, punch_time__lt=end)
    if filters["device_id"]:
        doors = doors.filter(device_id=filters["device_id"])
        people = people.filter(device_id=filters["device_id"])
    if request.GET.get("events") == "door":
        people = people.none()

    # The page is somewhere in the newest `last` rows of the two lists.
    last = page * page_size
    directory = Directory()
    entries = [
        (event.happened_at, 1, event.id, {
            "id": f"door-{event.id}",
            "device_name": event.device.name,
            "event": event.event,
            "label": event.get_event_display(),
            "alert": event.event in ALERTS,
            "detail": "",
        })
        for event in doors.select_related("device").order_by("-happened_at", "-id")[:last]
    ]
    for punch in people.select_related("device").order_by("-punch_time", "-id")[:last]:
        name = directory.name(punch.employee_pin, punch.device_id)
        entries.append((punch.punch_time, 0, punch.id, {
            "id": f"person-{punch.id}",
            "device_name": punch.device.name if punch.device else "Unknown",
            "event": "PERSON",
            "label": f"{name} ({punch.employee_pin})" if name else punch.employee_pin,
            "alert": False,
            "detail": protocol.verify_label(punch.verify_type),
        }))
    entries.sort(key=lambda entry: entry[:3], reverse=True)

    rows = []
    for moment, _, _, row in entries[last - page_size:last]:
        local = timezone.localtime(moment)
        rows.append({
            "date": local.date().isoformat(), "time": local.strftime("%H:%M:%S"), **row,
        })
    return JsonResponse({
        "doors": door_states(),
        "count": doors.count() + people.count(),
        "alerts": doors.filter(event__in=ALERTS).count(),
        "page": page,
        "page_size": page_size,
        "rows": rows,
    })
