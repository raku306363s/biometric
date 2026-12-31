from django.urls import path, re_path
from . import auth_views, device_settings, device_users, door_log, reports, views

ANY_ROLE = auth_views.require_roles("Administrator", "HR", "Viewer")
ADMIN_ONLY = auth_views.require_roles("Administrator")
ADMIN_OR_HR = auth_views.require_roles("Administrator", "HR")

urlpatterns = [
    path("health/", views.health, name="health"),

    # Browser authentication
    path("api/auth/csrf/", auth_views.csrf_token, name="csrf_token"),
    path("api/auth/login/", auth_views.login_view, name="login"),
    path("api/auth/session/", auth_views.session_status, name="session_status"),
    path("api/auth/logout/", auth_views.logout_view, name="logout"),

    # GUI APIs: Administrator, HR and Viewer
    path(
        "api/dashboard/",
        auth_views.require_roles("Administrator", "HR", "Viewer")(
            views.dashboard_api
        ),
        name="dashboard_api",
    ),
    path(
        "api/devices/",
        auth_views.require_roles("Administrator", "HR", "Viewer")(
            views.devices_api
        ),
        name="devices_api",
    ),
    path(
        "api/devices/save/",
        ADMIN_ONLY(device_settings.save_device),
        name="save_device",
    ),
    path(
        "api/devices/<int:device_id>/",
        auth_views.require_roles("Administrator", "HR", "Viewer")(
            views.device_detail_api
        ),
        name="device_detail_api",
    ),

    path(
        "api/device-users/",
        auth_views.require_roles("Administrator", "HR", "Viewer")(
            views.device_users_api
        ),
        name="device_users_api",
    ),
    path(
        "api/device-users/save/",
        ADMIN_ONLY(device_users.save_device_user),
        name="save_device_user",
    ),
    path(
        "api/device-users/delete/",
        ADMIN_ONLY(device_users.delete_device_user),
        name="delete_device_user",
    ),
    path(
        "api/device-users/sync/",
        ADMIN_OR_HR(views.sync_device_users),
        name="sync_device_users",
    ),
    path(
        "api/device-users/change-pin/",
        ADMIN_ONLY(device_users.change_device_user_pin),
        name="change_device_user_pin",
    ),
    path(
        "api/device-users/fingerprints/",
        ADMIN_ONLY(device_users.fingerprint_counts_api),
        name="fingerprint_counts_api",
    ),
    path(
        "api/device-user-changes/",
        ANY_ROLE(device_users.device_user_changes_api),
        name="device_user_changes_api",
    ),
    path(
        "api/device-user-changes/<int:change_id>/cancel/",
        ADMIN_ONLY(device_users.cancel_device_user_change),
        name="cancel_device_user_change",
    ),
    path(
        "api/employee-mappings/",
        auth_views.require_roles("Administrator", "HR", "Viewer")(
            views.employee_mappings_api
        ),
        name="employee_mappings_api",
    ),
    path(
        "api/employee-mappings/save/",
        ADMIN_OR_HR(views.save_employee_mapping),
        name="save_employee_mapping",
    ),
    path(
        "api/employee-mappings/use-pin/",
        ADMIN_OR_HR(views.use_pin_as_employee_code),
        name="use_pin_as_employee_code",
    ),
    path(
        "api/employee-mappings/<int:mapping_id>/delete/",
        ADMIN_OR_HR(views.delete_employee_mapping),
        name="delete_employee_mapping",
    ),

    path(
        "api/devices/<int:device_id>/commands/",
        ADMIN_ONLY(views.queue_device_command),
        name="queue_device_command",
    ),

    path("api/door-log/", ANY_ROLE(door_log.door_log_api), name="door_log_api"),

    # Attendance reports and downloads
    path(
        "api/attendance/today/",
        ANY_ROLE(reports.today_attendance_api),
        name="today_attendance_api",
    ),
    path(
        "api/reports/daily/",
        ANY_ROLE(reports.daily_report_api),
        name="daily_report_api",
    ),
    path(
        "api/reports/daily/export/",
        ANY_ROLE(reports.export_daily_report),
        name="daily_report_export",
    ),
    path(
        "api/reports/punches/",
        ANY_ROLE(reports.punches_report_api),
        name="punches_report_api",
    ),
    path(
        "api/reports/punches/export/",
        ANY_ROLE(reports.export_punches_report),
        name="punches_report_export",
    ),

    # Device communication remains independent of browser login
    re_path(
        r"^iclock/(?P<endpoint>cdata|getrequest|devicecmd)(?:\.aspx)?/?$",
        views.adms_receiver,
        name="adms_receiver",
    ),
]
