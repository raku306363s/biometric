from django.contrib import admin

from .models import (
    AttendancePunch,
    BiometricDevice,
    DeviceCommand,
    DeviceRequestLog,
    DeviceUser,
    EmployeePinMapping,
)


@admin.register(BiometricDevice)
class BiometricDeviceAdmin(admin.ModelAdmin):
    list_display = (
        "name", "serial_number", "ip_address", "port", "is_active",
        "purpose", "last_seen", "firmware_version", "user_count", "attendance_count",
    )
    search_fields = ("name", "serial_number", "ip_address")


@admin.register(DeviceRequestLog)
class DeviceRequestLogAdmin(admin.ModelAdmin):
    list_display = ("serial_number", "remote_ip", "method", "path", "received_at")
    search_fields = ("serial_number", "remote_ip", "path")
    readonly_fields = (
        "device", "serial_number", "remote_ip", "method",
        "path", "query_string", "content_type", "raw_body", "received_at"
    )


@admin.register(AttendancePunch)
class AttendancePunchAdmin(admin.ModelAdmin):
    list_display = ("employee_pin", "punch_time", "punch_state", "verify_type", "device", "synced_to_hrms")
    search_fields = ("employee_pin",)
    list_filter = ("device", "synced_to_hrms", "punch_state")
    date_hierarchy = "punch_time"


@admin.register(DeviceCommand)
class DeviceCommandAdmin(admin.ModelAdmin):
    list_display = ("device", "command", "status", "return_code", "created_at", "sent_at", "completed_at")
    list_filter = ("device", "status")


@admin.register(DeviceUser)
class DeviceUserAdmin(admin.ModelAdmin):
    list_display = ("device", "pin", "name", "card_number", "privilege")
    list_filter = ("device",)
    search_fields = ("pin", "name", "card_number")


@admin.register(EmployeePinMapping)
class EmployeePinMappingAdmin(admin.ModelAdmin):
    list_display = ("employee_code", "device", "device_pin", "status", "verified_at")
    list_filter = ("device", "status")
    search_fields = ("employee_code", "device_pin")
