"""
Attendance reports: daily first-in / last-out summary and punch listings,
as JSON for the web console and as CSV / Excel downloads.

Days are calendar days in the server time zone (Asia/Kolkata). The X990s
send state 5 for every punch, so a day's first punch is treated as "in"
and its last punch as "out". Night shifts that cross midnight show as two
separate days.
"""

import csv
import io
from collections import defaultdict
from datetime import date, datetime, time, timedelta

from django.db.models import Q
from django.http import HttpResponse, JsonResponse
from django.utils import timezone

from . import protocol
from .models import (
    AttendancePunch,
    BiometricDevice,
    DeviceUser,
    EmployeePinMapping,
)

MAX_RANGE_DAYS = 92
MAX_ABSENT_RANGE_DAYS = 31
MAX_EXPORT_ROWS = 100000

DAILY_COLUMNS = [
    ("date", "Date"),
    ("employee_pin", "Device PIN"),
    ("name", "Name"),
    ("employee_code", "Employee code"),
    ("status", "Status"),
    ("first_punch", "First punch"),
    ("last_punch", "Last punch"),
    ("worked", "Hours (first to last)"),
    ("punch_count", "Punches"),
    ("devices", "Devices"),
]

PUNCH_COLUMNS = [
    ("date", "Date"),
    ("time", "Time"),
    ("employee_pin", "Device PIN"),
    ("name", "Name"),
    ("employee_code", "Employee code"),
    ("device_name", "Device"),
    ("verify", "Verified by"),
    ("state", "Device state"),
    ("received_at", "Received at server"),
]


class ReportError(ValueError):
    pass


def _parse_date(value, default):
    if not value:
        return default
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ReportError(f"Invalid date: {value}. Use YYYY-MM-DD.") from exc


def parse_filters(params):
    today = timezone.localdate()
    start = _parse_date(params.get("start", "").strip(), today)
    end = _parse_date(params.get("end", "").strip(), start)

    if end < start:
        raise ReportError("End date is before start date.")
    if (end - start).days + 1 > MAX_RANGE_DAYS:
        raise ReportError(f"Choose a range of {MAX_RANGE_DAYS} days or fewer.")

    device_id = params.get("device_id", "").strip()
    if device_id and device_id != "all":
        try:
            device_id = int(device_id)
        except ValueError as exc:
            raise ReportError("Invalid device_id") from exc
    else:
        device_id = None

    return {
        "start": start,
        "end": end,
        "device_id": device_id,
        "pin": params.get("pin", "").strip()[:100],
        # "door" lists entries at doors that are not used for attendance.
        "door": params.get("log", "").strip() == "door",
        "include_absent": params.get("include_absent", "") in ("1", "true", "yes"),
    }


def _bounds(filters):
    tz = timezone.get_current_timezone()
    start = timezone.make_aware(datetime.combine(filters["start"], time.min), tz)
    end = timezone.make_aware(
        datetime.combine(filters["end"] + timedelta(days=1), time.min), tz
    )
    return start, end


def punch_queryset(filters):
    start, end = _bounds(filters)
    punches = AttendancePunch.objects.all()
    punches = punches.door_access() if filters["door"] else punches.attendance()
    punches = (
        punches
        .select_related("device")
        .filter(punch_time__gte=start, punch_time__lt=end)
    )
    if filters["device_id"]:
        punches = punches.filter(device_id=filters["device_id"])
    if filters["pin"]:
        punches = punches.filter(employee_pin__icontains=filters["pin"])
    return punches


class Directory:
    """Looks up names and employee codes for device PINs."""

    def __init__(self):
        self.names_by_device = {}
        self.names = {}
        for user in DeviceUser.objects.exclude(name="").only(
            "device_id", "pin", "name"
        ):
            self.names_by_device[(user.device_id, user.pin)] = user.name
            self.names.setdefault(user.pin, user.name)

        self.codes_by_device = {}
        self.codes = {}
        mappings = EmployeePinMapping.objects.exclude(status="REJECTED").only(
            "device_id", "device_pin", "employee_code", "status"
        )
        # Verified mappings win over pending ones.
        for mapping in sorted(mappings, key=lambda m: m.status == "VERIFIED"):
            self.codes_by_device[(mapping.device_id, mapping.device_pin)] = mapping.employee_code
            self.codes[mapping.device_pin] = mapping.employee_code

    def name(self, pin, device_id=None):
        return self.names_by_device.get((device_id, pin)) or self.names.get(pin, "")

    def code(self, pin, device_id=None):
        return self.codes_by_device.get((device_id, pin)) or self.codes.get(pin, "")


def _format_minutes(minutes):
    if minutes is None:
        return ""
    return f"{minutes // 60}:{minutes % 60:02d}"


def daily_rows(filters):
    directory = Directory()
    groups = defaultdict(list)

    for punch in punch_queryset(filters).order_by("punch_time"):
        local = timezone.localtime(punch.punch_time)
        groups[(local.date(), punch.employee_pin)].append((local, punch))

    rows = []
    for (day, pin), items in groups.items():
        first_time, first_punch = items[0]
        last_time, _ = items[-1]
        minutes = None
        if len(items) > 1:
            minutes = int((last_time - first_time).total_seconds() // 60)
        device_names = sorted({p.device.name for _, p in items if p.device})
        rows.append({
            "date": day.isoformat(),
            "employee_pin": pin,
            "name": directory.name(pin, first_punch.device_id),
            "employee_code": directory.code(pin, first_punch.device_id),
            "status": "Present" if len(items) > 1 else "Single punch",
            "first_punch": first_time.strftime("%H:%M:%S"),
            "last_punch": last_time.strftime("%H:%M:%S") if len(items) > 1 else "",
            "worked_minutes": minutes,
            "worked": _format_minutes(minutes),
            "punch_count": len(items),
            "devices": ", ".join(device_names),
        })

    if filters["include_absent"]:
        if (filters["end"] - filters["start"]).days + 1 > MAX_ABSENT_RANGE_DAYS:
            raise ReportError(
                f"Absent rows are limited to {MAX_ABSENT_RANGE_DAYS} days."
            )
        rows.extend(_absent_rows(filters, directory, groups))

    rows.sort(key=lambda r: (r["date"], r["name"].lower() or "~", r["employee_pin"]))
    return rows


def _absent_rows(filters, directory, groups):
    # People registered only at a door-access device are expected to punch
    # just for the days before it stopped taking attendance.
    start, _ = _bounds(filters)
    users = DeviceUser.objects.select_related("device").filter(
        Q(device__purpose=BiometricDevice.ATTENDANCE)
        | Q(device__door_only_from__gt=start)
    )
    if filters["device_id"]:
        users = users.filter(device_id=filters["device_id"])
    if filters["pin"]:
        users = users.filter(pin__icontains=filters["pin"])

    people = {}
    for user in users:
        until = date.max
        if user.device.purpose == BiometricDevice.DOOR:
            until = timezone.localdate(user.device.door_only_from)
        if user.pin not in people or until > people[user.pin][1]:
            people[user.pin] = (user.device_id, until)

    today = timezone.localdate()
    day = filters["start"]
    while day <= min(filters["end"], today):
        for pin, (device_id, until) in people.items():
            if day >= until or (day, pin) in groups:
                continue
            yield {
                "date": day.isoformat(),
                "employee_pin": pin,
                "name": directory.name(pin, device_id),
                "employee_code": directory.code(pin, device_id),
                "status": "Absent",
                "first_punch": "",
                "last_punch": "",
                "worked_minutes": None,
                "worked": "",
                "punch_count": 0,
                "devices": "",
            }
        day += timedelta(days=1)


def punch_rows(filters, limit=None, offset=0):
    directory = Directory()
    queryset = punch_queryset(filters).order_by("punch_time", "id")
    if limit is not None:
        queryset = queryset[offset:offset + limit]

    rows = []
    for punch in queryset:
        local = timezone.localtime(punch.punch_time)
        rows.append({
            "id": punch.id,
            "date": local.date().isoformat(),
            "time": local.strftime("%H:%M:%S"),
            "employee_pin": punch.employee_pin,
            "name": directory.name(punch.employee_pin, punch.device_id),
            "employee_code": directory.code(punch.employee_pin, punch.device_id),
            "device_name": punch.device.name if punch.device else "Unknown",
            "verify": protocol.verify_label(punch.verify_type),
            "state": protocol.state_label(punch.punch_state),
            "received_at": timezone.localtime(punch.received_at).strftime(
                "%Y-%m-%d %H:%M:%S"
            ),
        })
    return rows


def summarize(rows):
    return {
        "rows": len(rows),
        "present": sum(1 for r in rows if r["status"] == "Present"),
        "single_punch": sum(1 for r in rows if r["status"] == "Single punch"),
        "absent": sum(1 for r in rows if r["status"] == "Absent"),
        "employees": len({r["employee_pin"] for r in rows if r["punch_count"]}),
    }


# ---------------------------------------------------------------------------
# File output
# ---------------------------------------------------------------------------

def _filename(kind, filters, extension):
    start = filters["start"].isoformat()
    end = filters["end"].isoformat()
    span = start if start == end else f"{start}_to_{end}"
    prefix = "door-access" if filters["door"] else f"attendance-{kind}"
    return f"{prefix}-{span}.{extension}"


def _csv_safe(value):
    # Stop spreadsheet apps from running cell content as a formula.
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@"):
        return "'" + value
    return value


def build_csv(rows, columns, filename):
    buffer = io.StringIO()
    buffer.write("﻿")  # So Excel opens UTF-8 names correctly.
    writer = csv.writer(buffer)
    writer.writerow([label for _, label in columns])
    for row in rows:
        writer.writerow([_csv_safe(row.get(key, "")) for key, _ in columns])

    response = HttpResponse(buffer.getvalue(), content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


def build_xlsx(rows, columns, filename, title):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = title[:31]
    sheet.append([label for _, label in columns])
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="1F4E79")

    for row in rows:
        sheet.append([_csv_safe(row.get(key, "")) for key, _ in columns])

    for index, (key, label) in enumerate(columns, start=1):
        width = max(
            [len(label)] + [len(str(r.get(key, ""))) for r in rows[:500]]
        )
        sheet.column_dimensions[get_column_letter(index)].width = min(width + 2, 40)
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions

    buffer = io.BytesIO()
    workbook.save(buffer)
    response = HttpResponse(
        buffer.getvalue(),
        content_type=(
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        ),
    )
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


# ---------------------------------------------------------------------------
# Views
# ---------------------------------------------------------------------------

def _filters_or_error(request):
    if request.method != "GET":
        return None, JsonResponse({"error": "Method not allowed"}, status=405)
    try:
        return parse_filters(request.GET), None
    except ReportError as exc:
        return None, JsonResponse({"error": str(exc)}, status=400)


def daily_report_api(request):
    filters, error = _filters_or_error(request)
    if error:
        return error
    try:
        rows = daily_rows(filters)
    except ReportError as exc:
        return JsonResponse({"error": str(exc)}, status=400)

    return JsonResponse({
        "start": filters["start"].isoformat(),
        "end": filters["end"].isoformat(),
        "summary": summarize(rows),
        "rows": rows,
    })


def punches_report_api(request):
    filters, error = _filters_or_error(request)
    if error:
        return error

    try:
        page = max(int(request.GET.get("page", "1")), 1)
        page_size = min(max(int(request.GET.get("page_size", "100")), 1), 500)
    except ValueError:
        return JsonResponse({"error": "Invalid page"}, status=400)

    total = punch_queryset(filters).count()
    rows = punch_rows(filters, limit=page_size, offset=(page - 1) * page_size)

    return JsonResponse({
        "start": filters["start"].isoformat(),
        "end": filters["end"].isoformat(),
        "count": total,
        "page": page,
        "page_size": page_size,
        "rows": rows,
    })


def export_report(request, kind):
    filters, error = _filters_or_error(request)
    if error:
        return error

    file_format = request.GET.get("format", "csv").lower()
    if file_format not in ("csv", "xlsx"):
        return JsonResponse({"error": "format must be csv or xlsx"}, status=400)

    try:
        if kind == "daily":
            rows, columns, title = daily_rows(filters), DAILY_COLUMNS, "Daily attendance"
        else:
            rows = punch_rows(filters, limit=MAX_EXPORT_ROWS)
            columns, title = PUNCH_COLUMNS, "Punches"
    except ReportError as exc:
        return JsonResponse({"error": str(exc)}, status=400)

    if filters["door"]:
        title = "Door access"
    filename = _filename(kind, filters, file_format)
    if file_format == "csv":
        return build_csv(rows, columns, filename)
    return build_xlsx(rows, columns, filename, title)


def export_daily_report(request):
    return export_report(request, "daily")


def export_punches_report(request):
    return export_report(request, "punches")


# ---------------------------------------------------------------------------
# Today's attendance (live page)
# ---------------------------------------------------------------------------

def _work_start():
    from django.conf import settings

    value = getattr(settings, "ATTENDANCE_WORK_START", "09:30")
    try:
        hours, minutes = (int(part) for part in value.split(":")[:2])
        return time(hours, minutes)
    except ValueError:
        return time(9, 30)


def today_attendance_api(request):
    """
    GET ?date=YYYY-MM-DD (default today) [&device_id=]

    Present = at least one punch that day. Absent = registered device user
    with no punch. Late = first punch after ATTENDANCE_WORK_START plus
    ATTENDANCE_LATE_GRACE_MINUTES.
    """
    from django.conf import settings

    if request.method != "GET":
        return JsonResponse({"error": "Method not allowed"}, status=405)

    try:
        day = _parse_date(request.GET.get("date", "").strip(), timezone.localdate())
        params = {"start": day.isoformat(), "end": day.isoformat(), "include_absent": "1"}
        if request.GET.get("device_id"):
            params["device_id"] = request.GET["device_id"]
        filters = parse_filters(params)
        rows = daily_rows(filters)
    except ReportError as exc:
        return JsonResponse({"error": str(exc)}, status=400)

    work_start = _work_start()
    grace = int(getattr(settings, "ATTENDANCE_LATE_GRACE_MINUTES", 0))
    late_after = (
        datetime.combine(day, work_start) + timedelta(minutes=grace)
    ).time()

    present, absent = [], []
    for row in rows:
        if row["status"] == "Absent":
            absent.append(row)
            continue
        first = time.fromisoformat(row["first_punch"])
        row["late"] = first > late_after
        row["late_minutes"] = (
            int((datetime.combine(day, first) - datetime.combine(day, work_start)).total_seconds() // 60)
            if row["late"] else 0
        )
        row["inside"] = row["punch_count"] % 2 == 1
        present.append(row)

    present.sort(key=lambda r: r["first_punch"])
    absent.sort(key=lambda r: (r["name"].lower() or "~", r["employee_pin"]))

    recent = punch_rows(filters)[-25:][::-1]
    total_punches = punch_queryset(filters).count()

    return JsonResponse({
        "date": day.isoformat(),
        "is_today": day == timezone.localdate(),
        "generated_at": timezone.localtime().isoformat(),
        "work_start": work_start.strftime("%H:%M"),
        "late_after": late_after.strftime("%H:%M"),
        "summary": {
            "total_punches": total_punches,
            "present": len(present),
            "absent": len(absent),
            "late": sum(1 for r in present if r["late"]),
            "on_time": sum(1 for r in present if not r["late"]),
            "single_punch": sum(1 for r in present if r["punch_count"] == 1),
        },
        "present": present,
        "absent": absent,
        "recent_punches": recent,
    })
