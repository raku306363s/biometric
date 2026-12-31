"""
Client for Hikvision terminals (DS-K1T320EFWX) over ISAPI.

These terminals do not speak the eSSL/ZKTeco "iclock" push protocol, so the
server connects to them: JSON/XML over HTTP with digest authentication. The
terminal keeps its own event log (100,000 events), so punches made while the
server or the network is down are collected afterwards.

Kept free of database access; hikvision_sync.py stores the results.
"""

import re
import uuid
from datetime import datetime
from xml.etree import ElementTree

import requests
from requests.auth import HTTPDigestAuth

# The terminal returns at most 30 records per search page.
PAGE_SIZE = 30
MAX_PAGES = 5000
TIMEOUT = (5, 20)

ACCESS_EVENT = 5  # "major" type of all authentication events

# "minor" types that mean one person was recognised and let in, mapped to
# the verify codes the X990s use where one exists. Anything else (denied,
# door opened, door left open) is not a punch.
PASS_EVENTS = {
    0x01: "2",  # Card
    0x02: "Card + password",
    0x26: "1",  # Fingerprint
    0x28: "Card + fingerprint",
    0x2B: "Card + fingerprint + password",
    0x2E: "Fingerprint + password",
    0x36: "Face + fingerprint",
    0x39: "Face + password",
    0x3C: "Face + card",
    0x3F: "Face + password + fingerprint",
    0x42: "Face + card + fingerprint",
    0x45: "PIN + fingerprint",
    0x48: "PIN + fingerprint + password",
    0x4B: "15",  # Face
    0x4D: "PIN + face",
    0x65: "PIN + password",
}

# "minor" types about the door itself. Opened, closed, forced and held open
# need a door sensor wired to the terminal's door contact input.
DOOR_EVENTS = {
    0x15: "UNLOCKED",
    0x16: "LOCKED",
    0x17: "EXIT_BUTTON",
    0x19: "OPENED",
    0x1A: "CLOSED",
    0x1B: "FORCED",
    0x1C: "HELD_OPEN",
}

# attendanceStatus -> the state codes used by the X990s.
ATTENDANCE_STATES = {
    "checkIn": "0",
    "checkOut": "1",
    "breakOut": "2",
    "breakIn": "3",
    "overtimeIn": "4",
    "overtimeOut": "5",
}


class HikvisionError(Exception):
    """The terminal could not be read. The message is shown to users."""


class HikvisionAuthError(HikvisionError):
    """Wrong user name or password. Repeating it locks the account."""


def parse_time(value, default_tz):
    """ISO time from the terminal; without an offset it is local time."""
    try:
        parsed = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=default_tz)


def parse_event(event, default_tz):
    """Turn one AcsEvent record into a punch dict, or None if it is not one."""
    minor = event.get("minor")
    if event.get("major") != ACCESS_EVENT or minor not in PASS_EVENTS:
        return None
    pin = str(event.get("employeeNoString") or event.get("employeeNo") or "").strip()
    punch_time = parse_time(event.get("time", ""), default_tz)
    if not pin or pin == "0" or punch_time is None:
        return None
    return {
        "pin": pin[:100],
        "punch_time": punch_time,
        "verify": PASS_EVENTS[minor],
        "state": ATTENDANCE_STATES.get(event.get("attendanceStatus"), ""),
        "serial_no": event.get("serialNo", ""),
        "minor": minor,
    }


def parse_door_event(event, default_tz):
    """Turn one AcsEvent record into a door event, or None if it is not one."""
    minor = event.get("minor")
    if event.get("major") != ACCESS_EVENT or minor not in DOOR_EVENTS:
        return None
    happened_at = parse_time(event.get("time", ""), default_tz)
    if happened_at is None:
        return None
    return {
        "event": DOOR_EVENTS[minor],
        "happened_at": happened_at,
        "serial_no": event.get("serialNo", ""),
    }


class HikvisionClient:
    def __init__(self, host, port, username, password):
        self.base = f"http://{host}:{port}"
        self.credentials = (username, password)
        self.session = requests.Session()
        # The terminal is on the office network: never go through a proxy.
        self.session.trust_env = False

    def _request(self, method, path, **kwargs):
        try:
            response = self.session.request(
                method,
                self.base + path,
                # A new digest per request: a reused nonce expires after a
                # couple of calls on these terminals.
                auth=HTTPDigestAuth(*self.credentials),
                timeout=TIMEOUT,
                allow_redirects=False,
                **kwargs,
            )
        except requests.Timeout as exc:
            raise HikvisionError("The terminal did not answer in time.") from exc
        except requests.RequestException as exc:
            raise HikvisionError(
                "Cannot reach the terminal. Check its power, network and IP address."
            ) from exc

        if response.status_code == 401:
            raise HikvisionAuthError(
                "The terminal refused the user name or password (HIKVISION_USERNAME "
                "and HIKVISION_PASSWORD in .env), or the account is locked."
            )
        if response.status_code != 200:
            reason = re.search(
                r"subStatusCode\W+(\w+)", response.text[:2000]
            )
            detail = f": {reason.group(1)}" if reason else ""
            raise HikvisionError(
                f"The terminal answered HTTP {response.status_code}{detail} to {path}."
            )
        return response

    def _xml(self, path):
        response = self._request("GET", path)
        try:
            root = ElementTree.fromstring(response.content)
        except ElementTree.ParseError as exc:
            raise HikvisionError(f"Unreadable answer to {path}.") from exc
        return {
            element.tag.rsplit("}", 1)[-1]: (element.text or "").strip()
            for element in root
        }

    def _search(self, path, wrapper, answer, items, condition):
        """Yield every page (a list) of an ISAPI search."""
        # Some firmware refuses a searchID longer than 20 characters.
        search_id = uuid.uuid4().hex[:16]
        position = 0
        for _ in range(MAX_PAGES):
            response = self._request("POST", path, json={wrapper: {
                "searchID": search_id,
                "searchResultPosition": position,
                "maxResults": PAGE_SIZE,
                **condition,
            }})
            try:
                result = response.json()[answer]
                rows = result.get(items) or []
                status = result.get("responseStatusStrg", "")
            except (ValueError, KeyError, TypeError, AttributeError) as exc:
                raise HikvisionError(f"Unreadable answer to {path}.") from exc
            yield rows
            if status != "MORE":
                return
            if not rows:
                break
            position += len(rows)
        raise HikvisionError(f"The answer to {path} ended before the last record.")

    def device_info(self):
        return self._xml("/ISAPI/System/deviceInfo")

    def clock(self, default_tz):
        return parse_time(
            self._xml("/ISAPI/System/time").get("localTime", ""), default_tz
        )

    def event_pages(self, start, end):
        return self._search(
            "/ISAPI/AccessControl/AcsEvent?format=json",
            "AcsEventCond", "AcsEvent", "InfoList",
            {
                "major": ACCESS_EVENT,
                "minor": 0,  # All; sorted out by the parse functions.
                "startTime": start.isoformat(timespec="seconds"),
                "endTime": end.isoformat(timespec="seconds"),
            },
        )

    def users(self):
        pages = self._search(
            "/ISAPI/AccessControl/UserInfo/Search?format=json",
            "UserInfoSearchCond", "UserInfoSearch", "UserInfo", {},
        )
        return [user for page in pages for user in page]
