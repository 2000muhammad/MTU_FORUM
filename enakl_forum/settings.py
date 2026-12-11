from pathlib import Path
import os
from dotenv import load_dotenv
from django.utils.translation import gettext_lazy as _

load_dotenv()
BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = os.getenv("DJANGO_SECRET_KEY", "dev-only-change-me")
DEBUG = os.getenv("DJANGO_DEBUG", "1") == "1"
if not DEBUG and SECRET_KEY in {"", "change-me", "dev-only-change-me"}:
    from django.core.exceptions import ImproperlyConfigured

    raise ImproperlyConfigured(
        "DJANGO_SECRET_KEY must be set to a unique random value when DJANGO_DEBUG=0."
    )
ALLOWED_HOSTS = [h.strip() for h in os.getenv("DJANGO_ALLOWED_HOSTS", "127.0.0.1,localhost").split(",") if h.strip()]
CSRF_TRUSTED_ORIGINS = [
    origin.strip()
    for origin in os.getenv("SITE_BASE_URL", "").split(",")
    if origin.strip()
]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "core",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "core.middleware.PlatformVersionMiddleware",
    "django.middleware.locale.LocaleMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "core.middleware.SiteLogMiddleware",
    "core.maintenance.AutoMaintenanceMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "enakl_forum.urls"

TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates",
    "DIRS": [BASE_DIR / "templates"],
    "APP_DIRS": True,
    "OPTIONS": {"context_processors": [
        "django.template.context_processors.debug",
        "django.template.context_processors.request",
        "django.template.context_processors.i18n",
        "django.contrib.auth.context_processors.auth",
        "django.contrib.messages.context_processors.messages",
        "core.context_processors.app_ui",
    ]},
}]

WSGI_APPLICATION = "enakl_forum.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": os.getenv("DB_ENGINE", "django.db.backends.sqlite3"),
        "NAME": os.getenv("DB_NAME", BASE_DIR / "db.sqlite3"),
        "USER": os.getenv("DB_USER", ""),
        "PASSWORD": os.getenv("DB_PASSWORD", ""),
        "HOST": os.getenv("DB_HOST", ""),
        "PORT": os.getenv("DB_PORT", ""),
    }
}
if DATABASES["default"]["ENGINE"].endswith("sqlite3"):
    # Several requests write at once (presence heartbeat, site log, the page itself).
    # Wait for the other writer instead of failing with "database is locked".
    DATABASES["default"]["OPTIONS"] = {"timeout": 20, "transaction_mode": "IMMEDIATE"}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "ru"
LANGUAGES = [
    ("ru", _("Russian")),
    ("uz", _("Uzbek Latin")),
    ("uz-new", _("Uzbek new Latin")),
    ("uz-cyrl", _("Uzbek Cyrillic")),
    ("en", _("English")),
]
LOCALE_PATHS = [BASE_DIR / "locale"]
TIME_ZONE = "Asia/Tashkent"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"
MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "react_app_global"
LOGOUT_REDIRECT_URL = "login"
X_FRAME_OPTIONS = "SAMEORIGIN"
SESSION_COOKIE_AGE = int(os.getenv("SESSION_COOKIE_AGE", "3600"))
EMAIL_BACKEND = os.getenv("EMAIL_BACKEND", "django.core.mail.backends.console.EmailBackend")
DEFAULT_FROM_EMAIL = os.getenv("DEFAULT_FROM_EMAIL", "MTU FORUM <no-reply@mtu.local>")
SESSION_SAVE_EVERY_REQUEST = True
SESSION_EXPIRE_AT_BROWSER_CLOSE = False
REMEMBER_ME_COOKIE_AGE = int(os.getenv("REMEMBER_ME_COOKIE_AGE", str(60 * 60 * 24 * 30)))

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_API_KEY = os.getenv("TELEGRAM_API_KEY", "change-me-api-key")
TELEGRAM_BOT_USERNAME = os.getenv("TELEGRAM_BOT_USERNAME", "").strip().lstrip("@")
HRM_BASE_URL = os.getenv("HRM_BASE_URL", "")
HRM_CLIENT_ID = os.getenv("HRM_CLIENT_ID", "")
HRM_ENDPOINT_PATH = os.getenv("HRM_ENDPOINT_PATH", "/api/v1/integration/mobile-face/check-worker")
HRM_SECRET = os.getenv("HRM_SECRET", "")
HRM_PUBLIC_KEY = os.getenv("HRM_PUBLIC_KEY", "")
HRM_SECRET_TYPE = os.getenv("HRM_SECRET_TYPE", "")
HRM_SECRET_KEY = os.getenv("HRM_SECRET_KEY", HRM_SECRET)
HRM_VERIFY_SSL = os.getenv("HRM_VERIFY_SSL", "0") == "1"
API_NINJAS_API_KEY = os.getenv("API_NINJAS_API_KEY", "").strip()
AUTO_MAINTENANCE_ENABLED = os.getenv("AUTO_MAINTENANCE_ENABLED", "0") == "1"
AUTO_MAINTENANCE_INTERVAL = int(os.getenv("AUTO_MAINTENANCE_INTERVAL", str(24 * 60 * 60)))
BACKUP_RETENTION_DAYS = int(os.getenv("BACKUP_RETENTION_DAYS", "14"))

# --- Security hardening -----------------------------------------------------
# Number of reverse proxies (nginx, load balancer) in front of Django. Only when
# it is > 0 are X-Forwarded-For / X-Forwarded-Proto trusted; otherwise a client
# could spoof its address and bypass the login lockout.
TRUSTED_PROXY_COUNT = max(0, int(os.getenv("TRUSTED_PROXY_COUNT", "0")))
if TRUSTED_PROXY_COUNT:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

# One-time links from password-reset emails stay valid for one hour.
PASSWORD_RESET_TIMEOUT = int(os.getenv("PASSWORD_RESET_TIMEOUT", "3600"))

# The local image-hash comparison is not biometric authentication: a copy of a
# profile photo passes it. Face login therefore works only through a configured
# Face ID API unless this is explicitly switched on.
FACE_LOCAL_FALLBACK_ENABLED = os.getenv("FACE_LOCAL_FALLBACK_ENABLED", "0") == "1"

SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"

# Cookies are sent over HTTPS only on a production server. Set SECURE_COOKIES=0
# if the site is really served over plain HTTP.
_secure_cookies = os.getenv("SECURE_COOKIES", "0" if DEBUG else "1") == "1"
SESSION_COOKIE_SECURE = _secure_cookies
CSRF_COOKIE_SECURE = _secure_cookies
SECURE_SSL_REDIRECT = os.getenv("SECURE_SSL_REDIRECT", "0") == "1"
SECURE_HSTS_SECONDS = int(os.getenv("SECURE_HSTS_SECONDS", "0"))
SECURE_HSTS_INCLUDE_SUBDOMAINS = os.getenv("SECURE_HSTS_INCLUDE_SUBDOMAINS", "0") == "1"
