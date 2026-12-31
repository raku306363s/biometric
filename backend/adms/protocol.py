"""
Helpers for the ZKTeco / eSSL "iclock" push protocol (ADMS).

Kept free of database access so they can be unit tested on their own.

Observed on the X990 units (Push Service 2.0.3.test-20160304):

* GET  /iclock/cdata.aspx?SN=..&options=all&pushver=..   -> registration
* GET  /iclock/getrequest.aspx?SN=..[&INFO=Ver x,users,fps,logs,ip,..]
* POST /iclock/cdata.aspx?SN=..&table=ATTLOG&Stamp=9999   -> punches
* POST /iclock/devicecmd.aspx?SN=..                       -> command results

ATTLOG body lines are TAB separated:
    PIN <TAB> YYYY-MM-DD HH:MM:SS <TAB> state <TAB> verify <TAB> ... (5 more)
"""

import re
from datetime import datetime
from urllib.parse import parse_qsl


ATTLOG_DATETIME_FORMAT = "%Y-%m-%d %H:%M:%S"

# Meaning of the "verify" column on ZKTeco / eSSL firmware.
VERIFY_TYPES = {
    "0": "Password",
    "1": "Fingerprint",
    "2": "Card",
    "3": "Password",
    "4": "Card",
    "15": "Face",
}

# Meaning of the "state" column. The X990s here send 5 for every punch,
# which means the state key on the device is not configured, so reports
# use first/last punch of the day rather than trusting this value.
PUNCH_STATES = {
    "0": "Check in",
    "1": "Check out",
    "2": "Break out",
    "3": "Break in",
    "4": "Overtime in",
    "5": "Overtime out",
}

# Commands an administrator may queue from the web console.
ALLOWED_COMMANDS = {
    "INFO": "Ask the device to report its firmware and record counts",
    "CHECK": "Ask the device to re-check the server and upload new data",
    "DATA QUERY USERINFO": "Ask the device to upload its user list",
}


def parse_attlog_line(line):
    """
    Parse one ATTLOG line.

    Returns a dict with pin, punch_time (naive local datetime), state,
    verify and the original stripped line, or None if the line is not a
    usable attendance record.
    """
    line = line.strip()
    if not line:
        return None

    fields = [field.strip() for field in line.split("\t")]

    if len(fields) < 2:
        # Some firmware separates with spaces instead of tabs.
        parts = line.split()
        if len(parts) >= 3:
            fields = [parts[0], f"{parts[1]} {parts[2]}", *parts[3:]]

    if len(fields) < 2 or not fields[0]:
        return None

    try:
        punch_time = datetime.strptime(fields[1], ATTLOG_DATETIME_FORMAT)
    except ValueError:
        return None

    return {
        "pin": fields[0][:100],
        "punch_time": punch_time,
        "state": fields[2][:30] if len(fields) > 2 else "",
        "verify": fields[3][:30] if len(fields) > 3 else "",
        "line": line,
    }


def parse_info(info):
    """
    Parse the INFO query parameter sent with getrequest, e.g.
    "Ver 2.0.3.test-20160304,50,37,43296,192.168.1.224,10,-1,0,0,100".
    """
    if not info:
        return {}

    parts = [part.strip() for part in info.split(",")]

    def as_int(index):
        try:
            return int(parts[index])
        except (IndexError, ValueError):
            return None

    firmware = parts[0] if parts else ""
    if firmware.lower().startswith("ver "):
        firmware = firmware[4:]

    return {
        "firmware_version": firmware[:100],
        "user_count": as_int(1),
        "fingerprint_count": as_int(2),
        "attendance_count": as_int(3),
    }


def build_options_response(serial, settings):
    """
    Body returned to GET /iclock/cdata?options=all.

    `settings` is a mapping with the ADMS_* values from Django settings.
    """
    lines = [
        f"GET OPTION FROM: {serial}",
        f"ATTLOGStamp={settings['attlog_stamp']}",
        f"OPERLOGStamp={settings['operlog_stamp']}",
        "ATTPHOTOStamp=None",
        f"ErrorDelay={settings['error_delay']}",
        f"Delay={settings['delay']}",
        f"TransTimes={settings['trans_times']}",
        f"TransInterval={settings['trans_interval']}",
        f"TransFlag={settings['trans_flag']}",
        "Realtime=1",
        "Encrypt=0",
    ]
    if settings.get("timezone"):
        lines.append(f"TimeZone={settings['timezone']}")
    return "\n".join(lines) + "\n"


def parse_devicecmd_body(body):
    """
    Parse command results posted to /iclock/devicecmd, e.g.
    "ID=12&Return=0&CMD=INFO" (one result per line).
    """
    results = []
    for line in body.splitlines():
        line = line.strip()
        if not line or "ID=" not in line:
            continue
        values = dict(parse_qsl(line, keep_blank_values=True))
        try:
            command_id = int(values.get("ID", ""))
        except ValueError:
            continue
        results.append({
            "id": command_id,
            "return": values.get("Return", "")[:30],
            "cmd": values.get("CMD", ""),
        })
    return results


_SECRET_RE = re.compile(r"(?i)\b(Passwd|Password|TMP)=[^\t\r\n ]*")


def redact(text):
    """Remove passwords and fingerprint templates before a body is logged."""
    return _SECRET_RE.sub(lambda m: f"{m.group(1)}=***", text)


def verify_label(value):
    value = str(value or "")
    if value and not value.isdigit():
        return value  # Already text, e.g. "Face + fingerprint".
    return VERIFY_TYPES.get(value, f"Other ({value})" if value else "")


def state_label(value):
    return PUNCH_STATES.get(str(value), f"Other ({value})" if value else "")
