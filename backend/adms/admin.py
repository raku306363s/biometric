from django.contrib import admin
from .models import BiometricDevice, DeviceRequestLog, AttendancePunch


@admin.register(BiometricDevice)
class BiometricDeviceAdmin(admin.ModelAdmin):
    list_display = ("name", "serial_number", "ip_address", "port", "is_active", "last_seen")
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
    list_display = ("employee_pin", "punch_time", "punch_state", "device", "synced_to_hrms")
    search_fields = ("employee_pin",)
    list_filter = ("synced_to_hrms", "punch_state")
