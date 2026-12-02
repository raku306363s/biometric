import json
from functools import wraps

from django.contrib.auth import authenticate, login, logout
from django.http import JsonResponse
from django.middleware.csrf import get_token
from django.views.decorators.csrf import ensure_csrf_cookie, csrf_protect
from django.views.decorators.http import require_GET, require_POST


ROLE_NAMES = ("Administrator", "HR", "Viewer")


def get_user_role(user):
    """Return the user's highest assigned application role."""
    if user.is_superuser:
        return "Administrator"

    groups = set(user.groups.values_list("name", flat=True))

    for role in ROLE_NAMES:
        if role in groups:
            return role

    return "Unassigned"


def user_details(user):
    return {
        "username": user.get_username(),
        "is_staff": user.is_staff,
        "is_superuser": user.is_superuser,
        "role": get_user_role(user),
        "groups": list(user.groups.values_list("name", flat=True)),
    }


@ensure_csrf_cookie
@require_GET
def csrf_token(request):
    return JsonResponse({"csrfToken": get_token(request)})


@require_GET
def session_status(request):
    if not request.user.is_authenticated:
        return JsonResponse({"authenticated": False}, status=401)

    return JsonResponse({
        "authenticated": True,
        **user_details(request.user),
    })


@csrf_protect
@require_POST
def login_view(request):
    try:
        data = json.loads(request.body or "{}")
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JsonResponse({"error": "Invalid request"}, status=400)

    username = data.get("username", "")
    password = data.get("password", "")

    if not isinstance(username, str) or not isinstance(password, str):
        return JsonResponse({"error": "Invalid credentials"}, status=400)

    user = authenticate(request, username=username, password=password)

    if user is None:
        return JsonResponse(
            {"error": "Invalid username or password"},
            status=401,
        )

    if not user.is_active:
        return JsonResponse(
            {"error": "This account is disabled"},
            status=403,
        )

    login(request, user)

    return JsonResponse({
        "authenticated": True,
        **user_details(user),
        "csrfToken": get_token(request),
    })


@csrf_protect
@require_POST
def logout_view(request):
    logout(request)
    return JsonResponse({"authenticated": False})


def require_authenticated(view_func):
    @wraps(view_func)
    def wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return JsonResponse(
                {"error": "Authentication required"},
                status=401,
            )
        return view_func(request, *args, **kwargs)

    return wrapped


def require_roles(*allowed_roles):
    """Require login and membership in one of the specified roles."""
    def decorator(view_func):
        @wraps(view_func)
        def wrapped(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return JsonResponse(
                    {"error": "Authentication required"},
                    status=401,
                )

            role = get_user_role(request.user)

            if role not in allowed_roles:
                return JsonResponse(
                    {"error": "You do not have permission to access this resource"},
                    status=403,
                )

            return view_func(request, *args, **kwargs)

        return wrapped
    return decorator
