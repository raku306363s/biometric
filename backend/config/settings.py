import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = os.environ["DJANGO_SECRET_KEY"]
DEBUG = os.getenv("DJANGO_DEBUG", "False").lower() == "true"

ALLOWED_HOSTS = [
    "192.168.1.33",
    "localhost",
    "127.0.0.1",
    "biometric.wisilica.com",
    "biometric.wisilica.local",
] + [
    host.strip()
    for host in os.getenv("DJANGO_ALLOWED_HOSTS", "").split(",")
    if host.strip()
]

CSRF_TRUSTED_ORIGINS = [
    "http://192.168.1.33:8080",
    "http://biometric.wisilica.local:8080",
] + [
    origin.strip()
    for origin in os.getenv("DJANGO_CSRF_TRUSTED_ORIGINS", "").split(",")
    if origin.strip()
]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "adms",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

if os.getenv("DJANGO_DB") == "sqlite":
    # Only for running the test suite outside Docker.
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "test.sqlite3",
        }
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": os.environ["POSTGRES_DB"],
            "USER": os.environ["POSTGRES_USER"],
            "PASSWORD": os.environ["POSTGRES_PASSWORD"],
            "HOST": os.getenv("DB_HOST", "db"),
            "PORT": os.getenv("DB_PORT", "5432"),
            "CONN_MAX_AGE": 60,
        }
    }

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = "Asia/Kolkata"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"


# ---------------------------------------------------------------------------
# ADMS / iclock push protocol
# ---------------------------------------------------------------------------

def _csv_env(name):
    return [v.strip() for v in os.getenv(name, "").split(",") if v.strip()]


# Serial numbers that get the full protocol (registration options and the
# command queue). Use "*" for every active device. Devices not listed keep
# the old behaviour: every request answered with "OK". Attendance uploads
# are stored for all active devices either way.
ADMS_FULL_PROTOCOL_SERIALS = _csv_env("ADMS_FULL_PROTOCOL_SERIALS")

ADMS_OPTIONS = {
    "attlog_stamp": os.getenv("ADMS_ATTLOG_STAMP", "9999"),
    "operlog_stamp": os.getenv("ADMS_OPERLOG_STAMP", "9999"),
    "error_delay": os.getenv("ADMS_ERROR_DELAY", "60"),
    "delay": os.getenv("ADMS_DELAY", "30"),
    "trans_times": os.getenv("ADMS_TRANS_TIMES", "00:00;14:05"),
    "trans_interval": os.getenv("ADMS_TRANS_INTERVAL", "1"),
    # Older Push 2.x firmware expects the 10-digit bit mask:
    # AttLog, OpLog, AttPhoto, EnrollFP, EnrollUser, FPImag, ChgUser, ChgFP...
    # EnrollUser and ChgUser must be on, or users added on the device are
    # never uploaded.
    "trans_flag": os.getenv("ADMS_TRANS_FLAG", "1111101100"),
    # Leave empty so the device keeps its own clock settings.
    "timezone": os.getenv("ADMS_TIMEZONE", ""),
}

# How user add/edit/delete commands are written: "legacy" (DATA USER /
# DATA DEL_USER, Push 2.x firmware such as the X990's 2.0.3) or "new"
# (DATA UPDATE USERINFO / DATA DELETE USERINFO).
ADMS_USER_COMMAND_STYLE = os.getenv("ADMS_USER_COMMAND_STYLE", "legacy")

# A device counts as online if it polled within this many minutes.
ADMS_ONLINE_MINUTES = int(os.getenv("ADMS_ONLINE_MINUTES", "2"))

# Days of raw request logs kept by `manage.py prune_request_logs`.
ADMS_REQUEST_LOG_DAYS = int(os.getenv("ADMS_REQUEST_LOG_DAYS", "30"))

# ---------------------------------------------------------------------------
# Hikvision entrance terminal (read by `manage.py poll_hikvision`)
# ---------------------------------------------------------------------------

HIKVISION_USERNAME = os.getenv("HIKVISION_USERNAME", "admin")
HIKVISION_PASSWORD = os.getenv("HIKVISION_PASSWORD", "")
HIKVISION_POLL_SECONDS = max(int(os.getenv("HIKVISION_POLL_SECONDS", "30")), 5)

# Attendance page: first punch after this time (plus the grace minutes)
# counts as late.
ATTENDANCE_WORK_START = os.getenv("ATTENDANCE_WORK_START", "09:30")
ATTENDANCE_LATE_GRACE_MINUTES = int(os.getenv("ATTENDANCE_LATE_GRACE_MINUTES", "0"))

# Ask a device for its full user list when its reported user count differs
# from ours, at most once per this many minutes (0 turns it off).
ADMS_USER_RESYNC_MINUTES = int(os.getenv("ADMS_USER_RESYNC_MINUTES", "60"))
