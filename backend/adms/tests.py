from datetime import datetime

from django.contrib.auth.models import Group, User
from django.test import TestCase, override_settings
from django.utils import timezone

from . import protocol
from .models import (
    AttendancePunch,
    BiometricDevice,
    DeviceCommand,
    DeviceRequestLog,
    DeviceUser,
    EmployeePinMapping,
)

SN1 = "OIN6110056102601613"
SN2 = "OIN7050057051700938"
SAMPLE = "1011\t2026-12-01 16:34:31\t5\t1\t0\t0\t0\t0\t0\n"


class ProtocolTests(TestCase):
    def test_parse_attlog_line_from_x990(self):
        record = protocol.parse_attlog_line("WiINCDC275\t2026-12-01 16:10:41\t5\t1\t0\t0\t0\t0\t0")
        self.assertEqual(record["pin"], "WiINCDC275")
        self.assertEqual(record["punch_time"], datetime(2026, 12, 1, 16, 10, 41))
        self.assertEqual(record["state"], "5")
        self.assertEqual(record["verify"], "1")

    def test_parse_attlog_accepts_short_and_space_separated_lines(self):
        self.assertEqual(protocol.parse_attlog_line("5\t2026-12-01 16:12:05")["pin"], "5")
        record = protocol.parse_attlog_line("1004 2026-12-01 08:00:00 0 4")
        self.assertEqual(record["verify"], "4")

    def test_parse_attlog_rejects_garbage(self):
        self.assertIsNone(protocol.parse_attlog_line(""))
        self.assertIsNone(protocol.parse_attlog_line("1004\tnot-a-date\t5"))

    def test_parse_info(self):
        info = protocol.parse_info("Ver 2.0.3.test-20160304,50,37,43296,192.168.1.224,10,-1,0,0,100")
        self.assertEqual(info["firmware_version"], "2.0.3.test-20160304")
        self.assertEqual(info["user_count"], 50)
        self.assertEqual(info["fingerprint_count"], 37)
        self.assertEqual(info["attendance_count"], 43296)

    def test_devicecmd_and_redact(self):
        self.assertEqual(
            protocol.parse_devicecmd_body("ID=7&Return=0&CMD=INFO\n"),
            [{"id": 7, "return": "0", "cmd": "INFO"}],
        )
        self.assertEqual(
            protocol.redact("USER PIN=1 Name=A Passwd=1234 Card=9"),
            "USER PIN=1 Name=A Passwd=*** Card=9",
        )


# Tests must not depend on ADMS_FULL_PROTOCOL_SERIALS in the server's .env.
@override_settings(ADMS_FULL_PROTOCOL_SERIALS=[])
class ReceiverTests(TestCase):
    def setUp(self):
        self.device = BiometricDevice.objects.create(
            name="eSSL X990 - Device 1", serial_number=SN1, ip_address="192.168.1.224"
        )
        self.device2 = BiometricDevice.objects.create(
            name="eSSL X990 - Device 2", serial_number=SN2, ip_address="192.168.1.221"
        )

    def post_attlog(self, body, serial=SN1):
        return self.client.post(
            f"/iclock/cdata.aspx?SN={serial}&table=ATTLOG&Stamp=9999",
            data=body,
            content_type="text/plain",
        )

    def test_attlog_is_stored_once(self):
        response = self.post_attlog(SAMPLE)
        self.assertEqual(response.content, b"OK: 1")
        self.post_attlog(SAMPLE)
        self.assertEqual(AttendancePunch.objects.count(), 1)
        punch = AttendancePunch.objects.get()
        self.assertEqual(punch.employee_pin, "1011")
        self.assertEqual(
            timezone.localtime(punch.punch_time).strftime("%Y-%m-%d %H:%M:%S"),
            "2026-12-01 16:34:31",
        )
        self.device.refresh_from_db()
        self.assertEqual(self.device.attlog_stamp, "9999")
        self.assertIsNotNone(self.device.last_attlog_at)

    def test_dedupe_key_matches_original_receiver(self):
        import hashlib

        self.post_attlog(SAMPLE)
        expected = hashlib.sha256(f"{SN1}|{SAMPLE.strip()}".encode()).hexdigest()
        self.assertEqual(AttendancePunch.objects.get().transaction_key, expected)

    def test_unknown_device_is_logged_not_stored(self):
        response = self.post_attlog(SAMPLE, serial="UNKNOWN")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(AttendancePunch.objects.count(), 0)
        self.assertEqual(DeviceRequestLog.objects.count(), 1)

    def test_legacy_mode_answers_ok(self):
        response = self.client.get(f"/iclock/cdata.aspx?SN={SN1}&options=all")
        self.assertEqual(response.content, b"OK")

    @override_settings(ADMS_FULL_PROTOCOL_SERIALS=[SN1])
    def test_registration_returns_options(self):
        response = self.client.get(f"/iclock/cdata.aspx?SN={SN1}&options=all&pushver=2.2.14")
        body = response.content.decode()
        self.assertTrue(body.startswith(f"GET OPTION FROM: {SN1}\n"))
        self.assertIn("ATTLOGStamp=9999", body)
        self.assertIn("TransFlag=1111101100", body)
        self.assertNotIn("TimeZone", body)

        # Device 2 is not in the list and keeps the old answer.
        response = self.client.get(f"/iclock/cdata.aspx?SN={SN2}&options=all")
        self.assertEqual(response.content, b"OK")

    def test_getrequest_info_updates_device(self):
        self.client.get(
            f"/iclock/getrequest.aspx?SN={SN1}&INFO=Ver%202.0.3.test-20160304,50,37,43296,192.168.1.224,10,-1,0,0,100"
        )
        self.device.refresh_from_db()
        self.assertEqual(self.device.user_count, 50)
        self.assertEqual(self.device.attendance_count, 43296)
        self.assertIsNotNone(self.device.last_seen)

    @override_settings(ADMS_FULL_PROTOCOL_SERIALS=["*"])
    def test_command_queue_round_trip(self):
        command = DeviceCommand.objects.create(device=self.device, command="INFO")
        response = self.client.get(f"/iclock/getrequest.aspx?SN={SN1}")
        self.assertEqual(response.content.decode(), f"C:{command.id}:INFO\n")
        command.refresh_from_db()
        self.assertEqual(command.status, "SENT")

        # Nothing left to send.
        self.assertEqual(self.client.get(f"/iclock/getrequest.aspx?SN={SN1}").content, b"OK")

        self.client.post(
            f"/iclock/devicecmd.aspx?SN={SN1}",
            data=f"ID={command.id}&Return=0&CMD=INFO\n",
            content_type="text/plain",
        )
        command.refresh_from_db()
        self.assertEqual(command.status, "SUCCESS")

    def test_legacy_mode_does_not_send_commands(self):
        DeviceCommand.objects.create(device=self.device, command="INFO")
        self.assertEqual(self.client.get(f"/iclock/getrequest.aspx?SN={SN1}").content, b"OK")
        self.assertEqual(DeviceCommand.objects.get().status, "PENDING")

    def test_operlog_users_saved_and_password_redacted(self):
        self.client.post(
            f"/iclock/cdata.aspx?SN={SN1}&table=OPERLOG&Stamp=1",
            data="USER PIN=1011\tName=Basil\tPri=0\tPasswd=4321\tCard=55\n",
            content_type="text/plain",
        )
        user = DeviceUser.objects.get()
        self.assertEqual(user.pin, "1011")
        self.assertEqual(user.card_number, "55")
        self.assertNotIn("4321", DeviceRequestLog.objects.get().raw_body)


@override_settings(ADMS_FULL_PROTOCOL_SERIALS=[])
class ReportTests(TestCase):
    def setUp(self):
        self.device = BiometricDevice.objects.create(
            name="Door 1", serial_number=SN1, ip_address="192.168.1.224"
        )
        DeviceUser.objects.create(device=self.device, pin="1011", name="Basil")
        DeviceUser.objects.create(device=self.device, pin="1012", name="Anu")
        EmployeePinMapping.objects.create(
            device=self.device, device_pin="1011", employee_code="Intern1011", status="VERIFIED"
        )
        body = (
            "1011\t2026-12-01 09:02:00\t5\t1\t0\t0\t0\t0\t0\n"
            "1011\t2026-12-01 13:00:00\t5\t1\t0\t0\t0\t0\t0\n"
            "1011\t2026-12-01 18:32:30\t5\t1\t0\t0\t0\t0\t0\n"
            "WiINCDC275\t2026-12-01 10:00:00\t5\t4\t0\t0\t0\t0\t0\n"
        )
        self.client.post(
            f"/iclock/cdata.aspx?SN={SN1}&table=ATTLOG&Stamp=9999",
            data=body,
            content_type="text/plain",
        )

        hr = Group.objects.create(name="HR")
        self.user = User.objects.create_user("hr", password="pw-for-tests-only")
        self.user.groups.add(hr)

    def test_reports_need_login(self):
        self.assertEqual(self.client.get("/api/reports/daily/").status_code, 401)

    def test_daily_report(self):
        self.client.force_login(self.user)
        data = self.client.get(
            "/api/reports/daily/?start=2026-12-01&end=2026-12-01&include_absent=1"
        ).json()
        rows = {r["employee_pin"]: r for r in data["rows"]}
        self.assertEqual(rows["1011"]["first_punch"], "09:02:00")
        self.assertEqual(rows["1011"]["last_punch"], "18:32:30")
        self.assertEqual(rows["1011"]["worked"], "9:30")
        self.assertEqual(rows["1011"]["punch_count"], 3)
        self.assertEqual(rows["1011"]["employee_code"], "Intern1011")
        self.assertEqual(rows["1011"]["name"], "Basil")
        self.assertEqual(rows["WiINCDC275"]["status"], "Single punch")
        self.assertEqual(rows["1012"]["status"], "Absent")
        self.assertEqual(data["summary"]["present"], 1)

    def test_bad_range(self):
        self.client.force_login(self.user)
        response = self.client.get("/api/reports/daily/?start=2026-12-05&end=2026-12-01")
        self.assertEqual(response.status_code, 400)

    def test_punch_list_and_exports(self):
        self.client.force_login(self.user)
        data = self.client.get("/api/reports/punches/?start=2026-12-01").json()
        self.assertEqual(data["count"], 4)
        self.assertEqual(data["rows"][0]["verify"], "Fingerprint")

        csv_response = self.client.get(
            "/api/reports/daily/export/?start=2026-12-01&format=csv"
        )
        self.assertEqual(csv_response["Content-Type"], "text/csv; charset=utf-8")
        self.assertIn("attendance-daily-2026-12-01.csv", csv_response["Content-Disposition"])
        self.assertIn("Basil", csv_response.content.decode("utf-8-sig"))

        xlsx_response = self.client.get(
            "/api/reports/punches/export/?start=2026-12-01&format=xlsx"
        )
        self.assertEqual(xlsx_response.status_code, 200)
        self.assertTrue(xlsx_response.content.startswith(b"PK"))

    @override_settings(ADMS_FULL_PROTOCOL_SERIALS=[SN1])
    def test_only_admin_can_queue_commands(self):
        self.client.force_login(self.user)
        url = f"/api/devices/{self.device.id}/commands/"
        response = self.client.post(url, data={"command": "INFO"}, content_type="application/json")
        self.assertEqual(response.status_code, 403)

        admin = User.objects.create_superuser("admin", password="pw-for-tests-only")
        self.client.force_login(admin)
        response = self.client.post(url, data={"command": "REBOOT"}, content_type="application/json")
        self.assertEqual(response.status_code, 400)
        response = self.client.post(url, data={"command": "info"}, content_type="application/json")
        self.assertEqual(response.status_code, 201)
        self.assertEqual(DeviceCommand.objects.get().command, "INFO")


@override_settings(ADMS_FULL_PROTOCOL_SERIALS=[])
class EmployeeCodeTests(TestCase):
    def setUp(self):
        self.d1 = BiometricDevice.objects.create(name="Door 1", serial_number=SN1, ip_address="192.168.1.224")
        self.d2 = BiometricDevice.objects.create(name="Door 2", serial_number=SN2, ip_address="192.168.1.221")
        for device in (self.d1, self.d2):
            DeviceUser.objects.create(device=device, pin="WiINCDC275", name="Chilton")
        DeviceUser.objects.create(device=self.d2, pin="174", name="Jawad")
        EmployeePinMapping.objects.create(
            device=self.d2, device_pin="174", employee_code="WiINCDC174", status="VERIFIED"
        )
        self.hr = User.objects.create_user("hr", password="pw-for-tests-only")
        self.hr.groups.add(Group.objects.create(name="HR"))
        self.viewer = User.objects.create_user("viewer", password="pw-for-tests-only")
        self.viewer.groups.add(Group.objects.create(name="Viewer"))

    def post(self, url, data):
        return self.client.post(url, data=data, content_type="application/json")

    def test_viewer_cannot_edit(self):
        self.client.force_login(self.viewer)
        response = self.post("/api/employee-mappings/save/", {"device_pin": "174", "employee_code": "X"})
        self.assertEqual(response.status_code, 403)

    def test_save_for_all_devices_with_that_pin(self):
        self.client.force_login(self.hr)
        response = self.post(
            "/api/employee-mappings/save/",
            {"device_id": "all", "device_pin": "WiINCDC275", "employee_code": "WiINCDC275"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            EmployeePinMapping.objects.filter(device_pin="WiINCDC275", status="VERIFIED").count(), 2
        )
        self.assertIn("by hr", EmployeePinMapping.objects.filter(device_pin="WiINCDC275").first().notes)

    def test_duplicate_code_on_same_device_is_refused(self):
        self.client.force_login(self.hr)
        response = self.post(
            "/api/employee-mappings/save/",
            {"device_id": self.d2.id, "device_pin": "WiINCDC275", "employee_code": "WiINCDC174"},
        )
        self.assertEqual(response.status_code, 409)
        self.assertFalse(EmployeePinMapping.objects.filter(device_pin="WiINCDC275").exists())

    def test_use_pin_for_all_unmapped_keeps_existing(self):
        self.client.force_login(self.hr)
        data = self.post("/api/employee-mappings/use-pin/", {"all_unmapped": True}).json()
        self.assertEqual(data["updated"], 2)
        self.assertEqual(
            EmployeePinMapping.objects.get(device=self.d2, device_pin="174").employee_code, "WiINCDC174"
        )
        self.assertEqual(
            EmployeePinMapping.objects.get(device=self.d1, device_pin="WiINCDC275").employee_code, "WiINCDC275"
        )

    def test_unmapped_filter_and_delete(self):
        self.client.force_login(self.hr)
        users = self.client.get("/api/device-users/?mapping=unmapped").json()["device_users"]
        self.assertEqual({u["pin"] for u in users}, {"WiINCDC275"})
        all_users = self.client.get("/api/device-users/").json()["device_users"]
        jawad = next(u for u in all_users if u["pin"] == "174")
        self.assertEqual(jawad["employee_code"], "WiINCDC174")

        response = self.post(f"/api/employee-mappings/{jawad['mapping_id']}/delete/", {})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(EmployeePinMapping.objects.filter(device_pin="174").exists())


@override_settings(ADMS_FULL_PROTOCOL_SERIALS=[SN1])
class DeviceUserManagementTests(TestCase):
    def setUp(self):
        self.d1 = BiometricDevice.objects.create(name="Door 1", serial_number=SN1, ip_address="192.168.1.224")
        self.d2 = BiometricDevice.objects.create(name="Door 2", serial_number=SN2, ip_address="192.168.1.221")
        DeviceUser.objects.create(device=self.d1, pin="1011", name="Basil", privilege="0", card_number="55")
        self.admin = User.objects.create_superuser("admin", password="pw-for-tests-only")
        self.hr = User.objects.create_user("hr", password="pw-for-tests-only")
        self.hr.groups.add(Group.objects.create(name="HR"))

    def post(self, url, data):
        return self.client.post(url, data=data, content_type="application/json")

    def poll_and_ack(self, return_code="0"):
        body = self.client.get(f"/iclock/getrequest.aspx?SN={SN1}").content.decode()
        ids = [line.split(":")[1] for line in body.splitlines() if line.startswith("C:")]
        result = "\n".join(f"ID={i}&Return={return_code}&CMD=DATA" for i in ids)
        self.client.post(f"/iclock/devicecmd.aspx?SN={SN1}", data=result, content_type="text/plain")
        return body

    def test_hr_cannot_change_device_users(self):
        self.client.force_login(self.hr)
        response = self.post("/api/device-users/save/", {"device_id": self.d1.id, "pin": "1011", "name": "X"})
        self.assertEqual(response.status_code, 403)

    def test_edit_user_round_trip_and_password_not_kept(self):
        from .models import DeviceUserChange

        self.client.force_login(self.admin)
        response = self.post("/api/device-users/save/", {
            "device_id": self.d1.id, "pin": "1011", "name": "Basil Mathew",
            "privilege": "0", "card_number": "77", "password": "1234",
        })
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["changes"][0]["command"], "DATA USER PIN=1011\tName=Basil Mathew\tPri=0\tPasswd=***\tCard=77\tGrp=1")

        body = self.poll_and_ack()
        self.assertIn("Passwd=1234", body)  # the device does get the password
        self.assertNotIn("1234", DeviceCommand.objects.get().command)  # but it is not kept

        change = DeviceUserChange.objects.get()
        self.assertEqual(change.status, "ACKNOWLEDGED")
        user = DeviceUser.objects.get(device=self.d1, pin="1011")
        self.assertEqual((user.name, user.card_number), ("Basil Mathew", "77"))

    def test_add_new_user(self):
        self.client.force_login(self.admin)
        self.post("/api/device-users/save/", {"device_id": self.d1.id, "pin": "WiINCDC300", "name": "New Person"})
        self.poll_and_ack()
        self.assertTrue(DeviceUser.objects.filter(device=self.d1, pin="WiINCDC300").exists())

    def test_delete_needs_confirmation_and_failed_result_keeps_user(self):
        self.client.force_login(self.admin)
        response = self.post("/api/device-users/delete/", {"device_id": self.d1.id, "pin": "1011", "confirm_pin": "1"})
        self.assertEqual(response.status_code, 400)

        response = self.post("/api/device-users/delete/", {"device_id": self.d1.id, "pin": "1011", "confirm_pin": "1011"})
        self.assertEqual(response.status_code, 201)
        self.assertIn("DATA DEL_USER PIN=1011", self.poll_and_ack(return_code="-1"))
        self.assertTrue(DeviceUser.objects.filter(pin="1011").exists())

        self.post("/api/device-users/delete/", {"device_id": self.d1.id, "pin": "1011", "confirm_pin": "1011"})
        self.poll_and_ack()
        self.assertFalse(DeviceUser.objects.filter(pin="1011").exists())

    def test_device_not_enabled_is_refused(self):
        self.client.force_login(self.admin)
        response = self.post("/api/device-users/save/", {"device_id": self.d2.id, "pin": "1011", "name": "X"})
        self.assertEqual(response.status_code, 400)
        self.assertIn("not enabled", response.json()["error"])

    def test_validation_and_cancel(self):
        self.client.force_login(self.admin)
        bad = self.post("/api/device-users/save/", {"device_id": self.d1.id, "pin": "a b", "name": "X"})
        self.assertEqual(bad.status_code, 400)
        bad = self.post("/api/device-users/save/", {"device_id": self.d1.id, "pin": "1", "password": "abc"})
        self.assertEqual(bad.status_code, 400)

        change_id = self.post("/api/device-users/save/", {"device_id": self.d1.id, "pin": "1011", "name": "X"}).json()["changes"][0]["id"]
        self.assertEqual(self.post(f"/api/device-user-changes/{change_id}/cancel/", {}).status_code, 200)
        self.assertEqual(self.client.get(f"/iclock/getrequest.aspx?SN={SN1}").content, b"OK")

    @override_settings(ADMS_USER_COMMAND_STYLE="new")
    def test_new_command_style(self):
        self.client.force_login(self.admin)
        self.post("/api/device-users/delete/", {"device_id": "all", "pin": "1011", "confirm_pin": "1011"})
        self.assertEqual(DeviceCommand.objects.get().command, "DATA DELETE USERINFO PIN=1011")


@override_settings(ADMS_FULL_PROTOCOL_SERIALS=[SN1])
class BulkDeleteAndPinChangeTests(TestCase):
    def setUp(self):
        from .models import FingerprintTemplate

        self.d1 = BiometricDevice.objects.create(name="Door 1", serial_number=SN1, ip_address="192.168.1.224")
        for pin, name in [("1011", "Basil"), ("1012", "Anu"), ("1013", "Ravi")]:
            DeviceUser.objects.create(device=self.d1, pin=pin, name=name, privilege="0")
        EmployeePinMapping.objects.create(device=self.d1, device_pin="1011", employee_code="Intern1011", status="VERIFIED")
        FingerprintTemplate.objects.create(device=self.d1, pin="1011", finger_id=6, size=10, template="QUJD")
        self.client.post(
            f"/iclock/cdata.aspx?SN={SN1}&table=ATTLOG&Stamp=9999",
            data="1011\t2026-12-01 09:00:00\t5\t1\t0\t0\t0\t0\t0\n",
            content_type="text/plain",
        )
        self.admin = User.objects.create_superuser("admin", password="pw-for-tests-only")
        self.client.force_login(self.admin)

    def post(self, url, data):
        return self.client.post(url, data=data, content_type="application/json")

    def poll(self):
        body = self.client.get(f"/iclock/getrequest.aspx?SN={SN1}").content.decode()
        return [line for line in body.splitlines() if line.startswith("C:")]

    def ack(self, lines, code="0"):
        result = "\n".join(f"ID={line.split(':')[1]}&Return={code}&CMD=DATA" for line in lines)
        self.client.post(f"/iclock/devicecmd.aspx?SN={SN1}", data=result, content_type="text/plain")

    def test_bulk_delete_needs_count_confirmation(self):
        items = [{"device_id": self.d1.id, "pin": "1012"}, {"device_id": self.d1.id, "pin": "1013"}]
        self.assertEqual(self.post("/api/device-users/delete/", {"items": items, "confirm": "DELETE"}).status_code, 400)
        response = self.post("/api/device-users/delete/", {"items": items, "confirm": "delete 2"})
        self.assertEqual(response.status_code, 201)
        lines = self.poll()
        self.assertEqual(len(lines), 2)
        self.ack(lines)
        self.assertEqual(set(DeviceUser.objects.values_list("pin", flat=True)), {"1011"})

    def test_change_pin_full_sequence(self):
        from .models import DeviceUserChange, FingerprintTemplate

        response = self.post("/api/device-users/change-pin/", {
            "device_id": self.d1.id, "old_pin": "1011", "new_pin": "WiINCDC300",
            "name": "Basil", "privilege": "0", "card_number": "",
        })
        self.assertEqual(response.status_code, 201)

        step1 = self.poll()  # only the new user goes first
        self.assertEqual(len(step1), 1)
        self.assertIn("DATA USER PIN=WiINCDC300", step1[0])
        self.ack(step1)

        # Past attendance, employee code and fingerprints moved to the new PIN.
        self.assertEqual(AttendancePunch.objects.get().employee_pin, "WiINCDC300")
        self.assertEqual(EmployeePinMapping.objects.get().device_pin, "WiINCDC300")
        self.assertTrue(FingerprintTemplate.objects.filter(pin="WiINCDC300").exists())

        step2 = self.poll()  # fingerprint copy
        self.assertIn("DATA FP PIN=WiINCDC300\tFID=6", step2[0])
        self.assertIn("TMP=QUJD", step2[0])
        self.ack(step2)
        self.assertNotIn("QUJD", DeviceCommand.objects.get(id=int(step2[0].split(":")[1])).command)

        step3 = self.poll()  # old PIN removed last
        self.assertEqual(step3[0].split(":", 2)[2], "DATA DEL_USER PIN=1011")
        self.ack(step3)

        self.assertFalse(DeviceUser.objects.filter(pin="1011").exists())
        self.assertTrue(DeviceUser.objects.filter(pin="WiINCDC300").exists())
        change = DeviceUserChange.objects.get()
        self.assertIn("Old PIN 1011 removed", change.result_message)

    def test_failed_new_pin_keeps_old_user(self):
        self.post("/api/device-users/change-pin/", {"device_id": self.d1.id, "old_pin": "1011", "new_pin": "2011"})
        self.ack(self.poll(), code="-1")
        self.assertEqual(self.poll(), [])  # nothing else sent
        self.assertTrue(DeviceUser.objects.filter(pin="1011").exists())
        self.assertEqual(AttendancePunch.objects.get().employee_pin, "1011")
        self.assertEqual(
            DeviceCommand.objects.filter(return_code="skipped").count(), 2
        )

    def test_pin_already_used_is_refused(self):
        response = self.post("/api/device-users/change-pin/", {"device_id": self.d1.id, "old_pin": "1011", "new_pin": "1012"})
        self.assertEqual(response.status_code, 400)
        self.assertIn("already used", response.json()["error"])

    def test_fingerprint_upload_is_stored_and_redacted(self):
        from .models import FingerprintTemplate

        self.client.post(
            f"/iclock/cdata.aspx?SN={SN1}&table=OPERLOG&Stamp=2",
            data="FP PIN=1012\tFID=1\tSize=4\tValid=1\tTMP=WFla\n",
            content_type="text/plain",
        )
        self.assertEqual(FingerprintTemplate.objects.get(pin="1012").template, "WFla")
        self.assertNotIn("WFla", DeviceRequestLog.objects.order_by("-id").first().raw_body)


@override_settings(ADMS_FULL_PROTOCOL_SERIALS=[], ATTENDANCE_WORK_START="09:30", ATTENDANCE_LATE_GRACE_MINUTES=10)
class TodayAttendanceTests(TestCase):
    def setUp(self):
        self.d1 = BiometricDevice.objects.create(name="Door 1", serial_number=SN1, ip_address="192.168.1.224")
        for pin, name in [("1011", "Basil"), ("1012", "Anu"), ("1013", "Ravi")]:
            DeviceUser.objects.create(device=self.d1, pin=pin, name=name)
        body = (
            "1011\t2026-12-01 09:35:00\t5\t1\t0\t0\t0\t0\t0\n"   # within grace
            "1011\t2026-12-01 18:00:00\t5\t1\t0\t0\t0\t0\t0\n"
            "1012\t2026-12-01 10:05:00\t5\t1\t0\t0\t0\t0\t0\n"   # late by 35 min
        )
        self.client.post(
            f"/iclock/cdata.aspx?SN={SN1}&table=ATTLOG&Stamp=9999", data=body, content_type="text/plain"
        )
        viewer = User.objects.create_user("viewer", password="pw-for-tests-only")
        viewer.groups.add(Group.objects.create(name="Viewer"))
        self.client.force_login(viewer)

    def test_today_summary(self):
        data = self.client.get("/api/attendance/today/?date=2026-12-01").json()
        self.assertEqual(data["summary"], {
            "total_punches": 3, "present": 2, "absent": 1, "late": 1, "on_time": 1, "single_punch": 1,
        })
        self.assertEqual(data["late_after"], "09:40")
        rows = {r["employee_pin"]: r for r in data["present"]}
        self.assertFalse(rows["1011"]["late"])
        self.assertTrue(rows["1012"]["late"])
        self.assertEqual(rows["1012"]["late_minutes"], 35)
        self.assertTrue(rows["1012"]["inside"])
        self.assertEqual(data["absent"][0]["employee_pin"], "1013")
        self.assertEqual(data["recent_punches"][0]["time"], "18:00:00")


@override_settings(ADMS_FULL_PROTOCOL_SERIALS=[SN1], ADMS_USER_RESYNC_MINUTES=60)
class UserSyncTests(TestCase):
    def setUp(self):
        self.d1 = BiometricDevice.objects.create(name="Door 1", serial_number=SN1, ip_address="192.168.1.224")
        DeviceUser.objects.create(device=self.d1, pin="1011", name="Basil")

    def poll(self, info=""):
        return self.client.get(f"/iclock/getrequest.aspx?SN={SN1}{info}").content.decode()

    def test_count_mismatch_queues_one_user_query(self):
        info = "&INFO=Ver%202.0.3,2,37,43296,192.168.1.224,10,-1,0,0,100"
        self.assertIn("DATA QUERY USERINFO", self.poll(info))
        self.assertEqual(self.poll(info), "OK")  # rate-limited
        self.assertEqual(DeviceCommand.objects.count(), 1)

    def test_matching_count_queues_nothing(self):
        self.assertEqual(self.poll("&INFO=Ver%202.0.3,1,1,1,192.168.1.224"), "OK")

    def test_new_user_upload_appears(self):
        self.client.post(
            f"/iclock/cdata.aspx?SN={SN1}&table=OPERLOG&Stamp=5",
            data="USER PIN=WiINCDC290\tName=New Joiner\tPri=0\tPasswd=\tCard=[0000000000]\tGrp=1\tTZ=\n",
            content_type="text/plain",
        )
        self.assertTrue(DeviceUser.objects.filter(device=self.d1, pin="WiINCDC290", name="New Joiner").exists())

    def test_sync_button(self):
        hr = User.objects.create_user("hr", password="pw-for-tests-only")
        hr.groups.add(Group.objects.create(name="HR"))
        self.client.force_login(hr)
        data = self.client.post("/api/device-users/sync/").json()
        self.assertEqual(data["queued"], ["Door 1"])
        self.assertIn("C:", self.poll())
