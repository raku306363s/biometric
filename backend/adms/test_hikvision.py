import json
import threading
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import StringIO

from django.contrib.auth.models import Group, User
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone

from .models import AttendancePunch, BiometricDevice, DeviceUser, DoorEvent

SERIAL = "DS-K1T320EFWX20231227V040100ENFX1234567"


class FakeTerminal(BaseHTTPRequestHandler):
    """Behaves like the terminal: digest login and 30 records per page."""

    def log_message(self, *args):
        pass

    def answer(self, status, body, headers=()):
        payload = body.encode()
        self.send_response(status)
        for name, value in headers:
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def handle_request(self):
        state = self.server.state
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length)
        login = self.headers.get("Authorization", "")
        if not login.startswith("Digest") or state["locked"]:
            state["refused"] += bool(login)
            return self.answer(401, "", [(
                "WWW-Authenticate", 'Digest realm="t", nonce="n", qop="auth"')])
        if self.path == "/ISAPI/System/deviceInfo":
            return self.answer(200, (
                '<DeviceInfo xmlns="http://www.isapi.org/ver20/XMLSchema">'
                f"<serialNumber>{state['serial']}</serialNumber>"
                "<firmwareVersion>V4.1.0</firmwareVersion></DeviceInfo>"))
        if self.path == "/ISAPI/System/time":
            clock = (timezone.localtime() + state["drift"]).isoformat(timespec="seconds")
            return self.answer(200, f"<Time><localTime>{clock}</localTime></Time>")
        condition = next(iter(json.loads(body).values()))
        if len(condition["searchID"]) > 20:
            return self.answer(400, '{"subStatusCode": "badParameters"}')
        if "UserInfo" in self.path:
            rows, wrapper, items = state["users"], "UserInfoSearch", "UserInfo"
        else:
            start = datetime.fromisoformat(condition["startTime"])
            end = datetime.fromisoformat(condition["endTime"])
            rows = [e for e in state["events"]
                    if start <= datetime.fromisoformat(e["time"]) <= end]
            wrapper, items = "AcsEvent", "InfoList"
        position = condition["searchResultPosition"]
        if state["break_at"] is not None and position >= state["break_at"]:
            return self.answer(500, "")
        page = rows[position:position + min(condition["maxResults"], 30)]
        result = {
            "responseStatusStrg": (
                "NO MATCH" if not rows
                else "MORE" if position + len(page) < len(rows) else "OK"),
            "numOfMatches": len(page), "totalMatches": len(rows),
        }
        if page:
            result[items] = page
        self.answer(200, json.dumps({wrapper: result}))

    do_GET = do_POST = handle_request


@override_settings(HIKVISION_USERNAME="admin", HIKVISION_PASSWORD="pw-for-tests-only")
class HikvisionTests(TestCase):
    def setUp(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), FakeTerminal)
        self.state = self.server.state = {
            "serial": SERIAL, "drift": timedelta(0), "events": [], "locked": False,
            "refused": 0, "break_at": None,
            "users": [{"employeeNo": "1011", "name": "Basil", "localUIRight": True}],
        }
        threading.Thread(
            target=self.server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True
        ).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.device = BiometricDevice.objects.create(
            name="Main Entrance", serial_number="PENDING-1", ip_address="127.0.0.1",
            port=self.server.server_port, protocol="HIKVISION",
        )
        self.now = timezone.localtime().replace(microsecond=0)

    def event(self, minutes_ago, pin="1011", minor=75, **extra):
        moment = self.now - timedelta(minutes=minutes_ago)
        self.state["events"].append({
            "major": 5, "minor": minor, "time": moment.isoformat(),
            "employeeNoString": pin, "serialNo": len(self.state["events"]) + 1, **extra,
        })

    def poll(self):
        out = StringIO()
        call_command("poll_hikvision", "--once", stdout=out)
        self.device.refresh_from_db()
        return out.getvalue()

    def test_collects_every_page_once(self):
        for minute in range(75, 0, -1):
            self.event(minute)
        self.poll()
        self.assertEqual(AttendancePunch.objects.count(), 75)
        self.assertEqual(self.device.serial_number, SERIAL)
        self.assertEqual(self.device.last_error, "")
        self.assertIsNotNone(self.device.last_seen)
        self.event(0)
        self.poll()
        self.assertEqual(AttendancePunch.objects.count(), 76)

    def test_only_successful_authentication_is_a_punch(self):
        self.event(9, minor=75, attendanceStatus="checkIn")
        self.event(8, minor=38)
        self.event(7, minor=1)
        self.event(6, minor=0x36)
        self.event(5, minor=76)  # face not recognised
        self.event(4, minor=21, pin="")  # door unlocked
        self.poll()
        punches = AttendancePunch.objects.order_by("punch_time")
        self.assertEqual(
            [p.verify_type for p in punches], ["15", "1", "2", "Face + fingerprint"])
        self.assertEqual(punches[0].punch_state, "0")
        self.assertEqual(punches[0].punch_time, self.now - timedelta(minutes=9))

    def test_door_events_are_logged_with_people(self):
        self.poll()
        viewer = User.objects.create_user("viewer", password="pw-for-tests-only")
        viewer.groups.add(Group.objects.create(name="Viewer"))
        self.client.force_login(viewer)
        day = (self.now - timedelta(minutes=9)).date().isoformat()
        url = f"/api/door-log/?start={day}&end={self.now.date().isoformat()}"
        self.assertIsNone(self.client.get(url).json()["doors"][0]["state"])

        self.event(9)
        for minutes_ago, minor in [(8, 0x15), (7, 0x19), (6, 0x1C), (5, 0x1A), (4, 0x17), (3, 0x18)]:
            self.event(minutes_ago, minor=minor, pin="")
        self.poll()
        uploaded = self.device.last_attlog_at
        # Reading the same events again adds nothing.
        self.assertIn("0 new punches", self.poll())
        self.assertEqual(self.device.last_attlog_at, uploaded)
        self.assertEqual(DoorEvent.objects.count(), 5)
        self.assertEqual(AttendancePunch.objects.count(), 1)
        self.assertEqual(self.device.event_cursor, self.now - timedelta(minutes=4))

        data = self.client.get(url).json()
        self.assertEqual(
            [row["event"] for row in data["rows"]],
            ["EXIT_BUTTON", "CLOSED", "HELD_OPEN", "OPENED", "UNLOCKED", "PERSON"])
        self.assertEqual(data["rows"][-1]["label"], "Basil (1011)")
        self.assertEqual((data["count"], data["alerts"]), (6, 1))
        self.assertEqual(data["doors"][0]["state"], "CLOSED")
        second = self.client.get(url + "&page=2&page_size=4").json()
        self.assertEqual([r["event"] for r in second["rows"]], ["UNLOCKED", "PERSON"])
        self.assertEqual(self.client.get(url + "&events=door").json()["count"], 5)
        self.client.logout()
        self.assertEqual(self.client.get(url).status_code, 401)

    def test_interrupted_read_is_completed_later(self):
        for minute in range(300, 200, -1):
            self.event(minute)
        self.state["break_at"] = 60
        self.assertIn("HTTP 500", self.poll())
        self.assertIsNone(self.device.event_cursor)
        self.state["break_at"] = None
        self.poll()
        self.assertEqual(AttendancePunch.objects.count(), 100)

    def test_users_are_mirrored(self):
        DeviceUser.objects.create(device=self.device, pin="old", name="Left")
        self.poll()
        user = self.device.registered_users.get()
        self.assertEqual((user.pin, user.name, user.privilege), ("1011", "Basil", "14"))

    def test_wrong_clock_is_reported(self):
        self.state["drift"] = timedelta(minutes=-150)
        self.poll()
        self.assertIn("150 minutes behind", self.device.last_error)

    def test_clock_ahead_does_not_skip_later_punches(self):
        self.event(-600)
        self.poll()
        self.event(0)
        self.poll()
        self.assertEqual(AttendancePunch.objects.count(), 2)

    def test_refused_password_is_not_repeated(self):
        from adms.management.commands.poll_hikvision import Command

        self.state["locked"] = True
        next_full, wait_until = {}, {}
        for _ in range(3):
            Command().poll_all(next_full, wait_until)
        self.assertEqual(self.state["refused"], 1)
        self.device.refresh_from_db()
        self.assertIn("password", self.device.last_error)

    def test_offline_and_other_device(self):
        self.device.serial_number = "FX1234567"  # as printed on the label
        self.device.save()
        self.poll()
        self.assertEqual(self.device.serial_number, SERIAL)
        self.state["serial"] = "SOMETHING-ELSE"
        self.event(1)
        self.assertIn("has serial number SOMETHING-ELSE", self.poll())
        self.assertEqual(AttendancePunch.objects.count(), 0)
        self.device.port = 1
        self.device.save()
        self.assertIn("Cannot reach the terminal", self.poll())

    @override_settings(HIKVISION_PASSWORD="")
    def test_missing_password(self):
        self.assertIn("HIKVISION_PASSWORD is not set", self.poll())


@override_settings(ADMS_FULL_PROTOCOL_SERIALS=["*"])
class DevicePurposeTests(TestCase):
    def setUp(self):
        self.store = BiometricDevice.objects.create(
            name="Store", serial_number="S1", ip_address="192.168.1.224")
        self.entrance = BiometricDevice.objects.create(
            name="Entrance", serial_number=SERIAL, ip_address="192.168.1.50",
            port=80, protocol="HIKVISION")
        for device, pin in [(self.store, "1"), (self.store, "2"), (self.entrance, "1")]:
            DeviceUser.objects.create(device=device, pin=pin)
        for device, day in [(self.store, 1), (self.store, 2), (self.entrance, 2)]:
            AttendancePunch.objects.create(
                device=device, employee_pin="1",
                punch_time=timezone.make_aware(datetime(2026, 12, day, 9, 0)))
        self.login("Administrator")

    def login(self, role):
        user = User.objects.create_user(role, password="pw-for-tests-only")
        user.groups.add(Group.objects.create(name=role))
        self.client.force_login(user)

    def post(self, url, **data):
        return self.client.post(url, data=json.dumps(data), content_type="application/json")

    def make_store_door_only(self, **extra):
        return self.post("/api/devices/save/", **{
            "id": self.store.id, "name": "Production Store", "ip_address": "192.168.1.224",
            "port": 85, "purpose": "DOOR", "door_only_from": "2026-12-02", **extra})

    def test_door_punches_stop_counting_but_history_stays(self):
        self.assertEqual(self.make_store_door_only().status_code, 200)
        period = "start=2026-12-01&end=2026-12-02"
        data = self.client.get(f"/api/reports/daily/?{period}&include_absent=1").json()
        self.assertEqual(
            {(r["date"], r["employee_pin"], r["status"], r["devices"]) for r in data["rows"]},
            {
                ("2026-12-01", "1", "Single punch", "Production Store"),
                ("2026-12-01", "2", "Absent", ""),
                # PIN 2 exists only at the store room door: not absent.
                ("2026-12-02", "1", "Single punch", "Entrance"),
            })
        door = self.client.get(f"/api/reports/punches/?{period}&log=door").json()
        self.assertEqual([r["date"] for r in door["rows"]], ["2026-12-02"])
        self.assertEqual(self.client.get(f"/api/reports/punches/?{period}").json()["count"], 2)
        export = self.client.get(f"/api/reports/punches/export/?{period}&log=door&format=csv")
        self.assertIn("door-access-", export["Content-Disposition"])
        stats = self.client.get("/api/dashboard/").json()["statistics"]
        self.assertEqual(stats["attendance_records"], 2)

    def test_settings_validation(self):
        self.assertEqual(self.make_store_door_only(door_only_from="").status_code, 400)
        self.assertEqual(self.make_store_door_only(ip_address="x").status_code, 400)
        self.assertEqual(self.make_store_door_only(port=0).status_code, 400)

    def test_only_administrators_change_devices(self):
        self.login("HR")
        self.assertEqual(self.make_store_door_only().status_code, 403)

    def test_add_terminal_before_it_is_online(self):
        response = self.post(
            "/api/devices/save/", name="Side door", ip_address="192.168.1.51", port=80,
            purpose="ATTENDANCE")
        self.assertEqual(response.status_code, 201)
        device = response.json()["device"]
        self.assertEqual((device["protocol"], device["serial_number"]), ("HIKVISION", ""))
        self.assertFalse(device["is_online"])

    def test_console_does_not_send_iclock_commands_to_the_terminal(self):
        response = self.post("/api/device-users/save/", device_id="all", pin="9", name="N")
        self.assertEqual([c["device_name"] for c in response.json()["changes"]], ["Store"])
        response = self.post(
            "/api/device-users/save/", device_id=self.entrance.id, pin="9", name="N")
        self.assertIn("managed on the terminal", response.json()["error"])
        self.assertEqual(
            self.post(f"/api/devices/{self.entrance.id}/commands/", command="INFO").status_code,
            409)
