from django.urls import path, re_path
from . import views, auth_views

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
        "api/employee-mappings/",
        auth_views.require_roles("Administrator", "HR", "Viewer")(
            views.employee_mappings_api
        ),
        name="employee_mappings_api",
    ),

    # Device communication remains independent of browser login
    re_path(
        r"^iclock/(?P<endpoint>cdata|getrequest|devicecmd)(?:\.aspx)?/?$",
        views.adms_receiver,
        name="adms_receiver",
    ),
]
