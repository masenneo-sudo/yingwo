import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent
SECRET_KEY = os.environ["DJANGO_SECRET"]
LOCAL = os.getenv("LOCAL_PREVIEW") == "1"
DEBUG = False
AI_MODE = os.getenv("AI_MODE", "demo")
API_KEY = os.getenv("OPENAI_API_KEY", "")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
if AI_MODE not in ("demo", "openai") or (AI_MODE == "openai" and not API_KEY):
    raise ImproperlyConfigured("AI_MODE must be demo or openai with OPENAI_API_KEY")
ALLOWED_HOSTS = os.getenv("ALLOWED_HOSTS", "localhost,127.0.0.1").split(",")
ROOT_URLCONF = "config.urls"
LANGUAGE_CODE = "zh-hans"
TIME_ZONE = "UTC"
USE_TZ = True
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "rest_framework.authtoken",
    "drf_spectacular",
    "studio",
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
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "studio" / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": ["django.template.context_processors." + p for p in ("request",)]
            + [
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ]
        },
    }
]
DATABASES = (
    {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": "still",
            "USER": "still",
            "PASSWORD": os.environ.get("DB_PASSWORD"),
            "HOST": os.getenv("DB_HOST"),
        }
    }
    if os.getenv("DB_HOST")
    else {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": os.getenv("LOCAL_DB", BASE_DIR / "data.sqlite3"),
            "OPTIONS": {"timeout": 15, "transaction_mode": "IMMEDIATE"},
        }
    }
)
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "data/static"
MEDIA_ROOT = os.getenv("PHOTO_ROOT", BASE_DIR / "data/photos")
if bucket := os.getenv("S3_BUCKET"):
    STORAGES = {
        "default": {
            "BACKEND": "storages.backends.s3.S3Storage",
            "OPTIONS": {
                "bucket_name": bucket,
                "default_acl": None,
                "file_overwrite": False,
                "object_parameters": {"CacheControl": "no-store", "ServerSideEncryption": "AES256"},
            },
        },
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    }
SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = SECURE_SSL_REDIRECT = not LOCAL
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["rest_framework.authentication.TokenAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "DEFAULT_THROTTLE_CLASSES": [
        "rest_framework.throttling.AnonRateThrottle",
        "rest_framework.throttling.UserRateThrottle",
    ],
    "DEFAULT_THROTTLE_RATES": {"anon": "30/minute", "user": "180/minute"},
}
DATA_UPLOAD_MAX_MEMORY_SIZE = 18000000
EMAIL_BACKEND = "django.core.mail.backends." + (
    "console.EmailBackend" if LOCAL else "smtp.EmailBackend"
)
EMAIL_HOST = os.getenv("SMTP_HOST", "")
EMAIL_PORT = 587
EMAIL_USE_TLS = True
EMAIL_HOST_USER = os.getenv("SMTP_USER", "")
EMAIL_HOST_PASSWORD = os.getenv("SMTP_PASS", "")
DEFAULT_FROM_EMAIL = os.getenv("EMAIL_FROM", "preview@localhost")

# Only the isolated ingress network can reach Gunicorn. Nginx overwrites these headers.
if os.getenv("STILL_EDGE") == "1":
    if LOCAL:
        raise ImproperlyConfigured("Local preview must be off behind the public proxy")
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_HSTS_SECONDS = 86400
    MIDDLEWARE.insert(1, "whitenoise.middleware.WhiteNoiseMiddleware")
    REST_FRAMEWORK["NUM_PROXIES"] = 1
    SESSION_COOKIE_NAME = "__Host-still-session"
    CSRF_COOKIE_NAME = "__Host-still-csrf"
    SESSION_COOKIE_AGE = 28800

# Explicitly opt into operator-issued codes for invite-only installations without SMTP.
MANUAL_CODES = os.getenv("STILL_MANUAL_CODES") == "1"
if MANUAL_CODES and (LOCAL or EMAIL_HOST or AI_MODE != "demo"):
    raise ImproperlyConfigured("Manual codes require an invite-only deployment with demo as the base mode and no SMTP")
