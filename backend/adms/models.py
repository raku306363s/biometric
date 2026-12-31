from django.conf import settings
from django.db import models


class BiometricDevice(models.Model):
    ICLOCK = "ICLOCK"
    HIKVISION = "HIKVISION"
    PROTOCOL_CHOICES = [
        (ICLOCK, "eSSL / ZKTeco (device sends to the server)"),
        (HIKVISION, "Hikvision ISAPI (server reads the device)"),
    ]
    ATTENDANCE = "ATTENDANCE"
    DOOR = "DOOR"
    PURPOSE_CHOICES = [
        (ATTENDANCE, "Attendance"),
        (DOOR, "Door access only"),
    ]
    # Stands in for the serial number until a terminal is first reached.
    PENDING_SERIAL = "PENDING-"

    name = models.CharField(max_length=100)
    serial_number = models.CharField(max_length=100, unique=True)
    ip_address = models.GenericIPAddressField()
    port = models.PositiveIntegerField(default=85)
    is_active = models.BooleanField(default=True)
    last_seen = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    # Reported by the device itself (INFO on getrequest).
    firmware_version = models.CharField(max_length=100, blank=True)
    user_count = models.PositiveIntegerField(null=True, blank=True)
    fingerprint_count = models.PositiveIntegerField(null=True, blank=True)
    attendance_count = models.PositiveIntegerField(null=True, blank=True)
    info_updated_at = models.DateTimeField(null=True, blank=True)

    # Push protocol bookkeeping.
    registered_at = models.DateTimeField(null=True, blank=True)
    attlog_stamp = models.CharField(max_length=30, blank=True)
    operlog_stamp = models.CharField(max_length=30, blank=True)
    last_attlog_at = models.DateTimeField(null=True, blank=True)

    protocol = models.CharField(
        max_length=20, choices=PROTOCOL_CHOICES, default=ICLOCK
    )
    purpose = models.CharField(
        max_length=20, choices=PURPOSE_CHOICES, default=ATTENDANCE
    )
    # For DOOR devices: punches before this moment still count as attendance.
    door_only_from = models.DateTimeField(null=True, blank=True)
    # Hikvision only: time of the newest event read, and the last problem.
    event_cursor = models.DateTimeField(null=True, blank=True)
    last_error = models.CharField(max_length=255, blank=True)

    @property
    def serial_pending(self):
        return self.serial_number.startswith(self.PENDING_SERIAL)

    def __str__(self):
        return f"{self.name} ({self.serial_number})"


class DeviceRequestLog(models.Model):
    device = models.ForeignKey(
        BiometricDevice,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
    )
    serial_number = models.CharField(max_length=100, blank=True)
    remote_ip = models.GenericIPAddressField(null=True, blank=True)
    method = models.CharField(max_length=10)
    path = models.CharField(max_length=255)
    query_string = models.TextField(blank=True)
    content_type = models.CharField(max_length=255, blank=True)
    raw_body = models.TextField(blank=True)
    received_at = models.DateTimeField(auto_now_add=True, db_index=True)

    def __str__(self):
        return f"{self.method} {self.path} - {self.received_at}"


class AttendancePunchQuerySet(models.QuerySet):
    _DOOR = models.Q(device__purpose=BiometricDevice.DOOR) & (
        models.Q(device__door_only_from__isnull=True)
        | models.Q(punch_time__gte=models.F("device__door_only_from"))
    )

    def attendance(self):
        """Punches that count for attendance."""
        return self.filter(
            models.Q(device__isnull=True)
            | models.Q(device__purpose=BiometricDevice.ATTENDANCE)
            | models.Q(punch_time__lt=models.F("device__door_only_from"))
        )

    def door_access(self):
        """Entries at doors that are not used for attendance."""
        return self.filter(self._DOOR)


class AttendancePunch(models.Model):
    objects = AttendancePunchQuerySet.as_manager()

    device = models.ForeignKey(
        BiometricDevice,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
    )
    employee_pin = models.CharField(max_length=100)
    punch_time = models.DateTimeField(null=True, blank=True)
    punch_state = models.CharField(max_length=30, blank=True)
    verify_type = models.CharField(max_length=30, blank=True)
    raw_data = models.TextField(blank=True)
    transaction_key = models.CharField(
        max_length=128,
        unique=True,
        null=True,
        blank=True,
    )
    received_at = models.DateTimeField(auto_now_add=True)
    synced_to_hrms = models.BooleanField(default=False)

    class Meta:
        indexes = [
            models.Index(fields=["punch_time"], name="adms_punch_time_idx"),
            models.Index(
                fields=["employee_pin", "punch_time"],
                name="adms_punch_pin_time_idx",
            ),
        ]

    def __str__(self):
        return f"{self.employee_pin} - {self.punch_time}"


class DoorEvent(models.Model):
    """What happened to the door itself, as reported by its device."""

    EVENT_CHOICES = [
        ("UNLOCKED", "Lock released"),
        ("LOCKED", "Lock closed"),
        ("EXIT_BUTTON", "Exit button pressed"),
        ("OPENED", "Door opened"),
        ("CLOSED", "Door closed"),
        ("FORCED", "Door forced open"),
        ("HELD_OPEN", "Door held open too long"),
    ]
    # Only reported when a door sensor is wired to the device.
    SENSOR_EVENTS = ("OPENED", "CLOSED", "FORCED", "HELD_OPEN")

    device = models.ForeignKey(
        BiometricDevice,
        on_delete=models.CASCADE,
        related_name="door_events",
    )
    event = models.CharField(max_length=20, choices=EVENT_CHOICES)
    happened_at = models.DateTimeField()
    transaction_key = models.CharField(max_length=128, unique=True)
    received_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [
            models.Index(fields=["happened_at"], name="adms_door_time_idx"),
            models.Index(
                fields=["device", "happened_at"], name="adms_door_device_time_idx"
            ),
        ]

    def __str__(self):
        return f"{self.device.name} - {self.event} - {self.happened_at}"


class DeviceUser(models.Model):
    device = models.ForeignKey(
        BiometricDevice,
        on_delete=models.CASCADE,
        related_name="registered_users",
    )
    pin = models.CharField(max_length=100)
    name = models.CharField(max_length=200, blank=True)
    privilege = models.CharField(max_length=30, blank=True)
    card_number = models.CharField(max_length=100, blank=True)
    raw_data = models.TextField(blank=True)
    last_seen_on_device = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["device", "pin"],
                name="unique_device_user_pin",
            )
        ]
        ordering = ["pin"]

    def __str__(self):
        return f"{self.device.name} - {self.pin}"


class DeviceCommand(models.Model):
    STATUS_CHOICES = [
        ("WAITING", "Waiting for an earlier command"),
        ("PENDING", "Pending"),
        ("SENT", "Sent"),
        ("SUCCESS", "Success"),
        ("FAILED", "Failed"),
    ]

    device = models.ForeignKey(
        BiometricDevice,
        on_delete=models.CASCADE,
        related_name="commands",
    )
    # Text, not CharField: fingerprint copy commands are several KB long.
    command = models.TextField()
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default="PENDING",
    )
    device_command_id = models.PositiveIntegerField(
        null=True,
        blank=True,
        unique=True,
    )
    return_code = models.CharField(max_length=30, blank=True)
    # A WAITING command is released only when its parent succeeds.
    parent = models.ForeignKey(
        "self",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="followups",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["created_at"]

    def __str__(self):
        return f"{self.device.name} - {self.command} - {self.status}"

class EmployeePinMapping(models.Model):
    STATUS_CHOICES = [
        ("PENDING", "Pending"),
        ("VERIFIED", "Verified"),
        ("REJECTED", "Rejected"),
    ]

    employee_code = models.CharField(max_length=100)
    device = models.ForeignKey(
        BiometricDevice,
        on_delete=models.CASCADE,
        related_name="employee_pin_mappings",
    )
    device_pin = models.CharField(max_length=100)
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default="PENDING",
    )
    verified_at = models.DateTimeField(null=True, blank=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["device", "device_pin"],
                name="unique_device_pin_mapping",
            ),
            models.UniqueConstraint(
                fields=["device", "employee_code"],
                name="unique_employee_per_device",
            ),
        ]
        ordering = ["employee_code", "device"]

    def __str__(self):
        return f"{self.employee_code} - {self.device.name} - {self.device_pin}"



class DeviceUserChange(models.Model):
    STATUS_CHOICES = [
        ("PENDING", "Pending"),
        ("SENT", "Sent"),
        ("ACKNOWLEDGED", "Acknowledged"),
        ("FAILED", "Failed"),
        ("VERIFIED", "Verified"),
    ]

    device = models.ForeignKey(
        BiometricDevice,
        on_delete=models.CASCADE,
        related_name="user_changes",
    )
    device_user = models.ForeignKey(
        DeviceUser,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="change_history",
    )
    pin = models.CharField(max_length=100)

    ACTION_CHOICES = [
        ("UPDATE", "Add or edit"),
        ("DELETE", "Delete"),
        ("PIN", "Change PIN"),
    ]
    action = models.CharField(
        max_length=10,
        choices=ACTION_CHOICES,
        default="UPDATE",
    )
    new_pin = models.CharField(max_length=100, blank=True)
    old_privilege = models.CharField(max_length=30, blank=True)
    new_privilege = models.CharField(max_length=30, blank=True)
    password_changed = models.BooleanField(default=False)

    old_name = models.CharField(max_length=200, blank=True)
    old_card_number = models.CharField(max_length=100, blank=True)
    new_name = models.CharField(max_length=200, blank=True)
    new_card_number = models.CharField(max_length=100, blank=True)

    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="biometric_user_changes",
    )
    command = models.OneToOneField(
        DeviceCommand,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="user_change",
    )

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default="PENDING",
    )
    result_message = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    verified_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.device.name} - PIN {self.pin} - {self.status}"



class FingerprintTemplate(models.Model):
    """
    Fingerprint templates uploaded by a device (OPERLOG "FP PIN=.. FID=.."),
    kept so a user's fingerprints can be copied to a new PIN.
    """

    device = models.ForeignKey(
        BiometricDevice,
        on_delete=models.CASCADE,
        related_name="fingerprint_templates",
    )
    pin = models.CharField(max_length=100)
    finger_id = models.PositiveSmallIntegerField()
    size = models.PositiveIntegerField(default=0)
    valid = models.CharField(max_length=10, default="1")
    template = models.TextField()
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["device", "pin", "finger_id"],
                name="unique_fingerprint_per_finger",
            )
        ]

    def __str__(self):
        return f"{self.device.name} - {self.pin} - finger {self.finger_id}"
