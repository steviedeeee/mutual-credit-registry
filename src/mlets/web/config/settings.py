"""Django settings for the mlets web application.

The domain rules live in :mod:`mlets.domain` and are framework-free. This
module wires Django to the same Postgres schema that the domain tests use,
so there is exactly one definition of the data.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

# src/mlets/web/config/settings.py -> parents[4] is the repository root.
BASE_DIR = Path(__file__).resolve().parents[4]

# `manage.py test` uses the simple static storage: the test runner does not
# collect static files, so a manifest storage would have nothing to look up.
TESTING = "test" in sys.argv


def env(key: str, default: str | None = None) -> str | None:
    return os.environ.get(key, default)


def env_bool(key: str, default: bool = False) -> bool:
    raw = os.environ.get(key)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


# ---------------------------------------------------------------------
# Core
# ---------------------------------------------------------------------

# Debug is off unless asked for. With it off, a real secret key is required, and
# the session and CSRF cookies are sent only over HTTPS. Local development sets
# DJANGO_DEBUG=1 and may omit the key.
DEBUG = env_bool("DJANGO_DEBUG", False)
SECRET_KEY = env("DJANGO_SECRET_KEY")
if not SECRET_KEY:
    if not DEBUG:
        raise ImproperlyConfigured(
            "DJANGO_SECRET_KEY must be set unless DJANGO_DEBUG=1 (local development)."
        )
    SECRET_KEY = "dev-only-insecure-key-change-me"
SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SECURE = not DEBUG
# Caddy terminates TLS and forwards the original scheme. The QR code and
# absolute links must be https in production.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

# Set when the app sits behind a reverse proxy that sets X-Forwarded-For (Caddy,
# in docker-compose). Login throttling then counts the real client address.
MLETS_TRUST_PROXY = env_bool("MLETS_TRUST_PROXY", False)
ALLOWED_HOSTS = [
    h.strip() for h in (env("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1") or "").split(",")
    if h.strip()
]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django_htmx",
    "mlets.web.core",
    "mlets.web.accounts",
    "mlets.web.ledger",
    "mlets.web.communities",
    "mlets.web.listings",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "mlets.web.core.middleware.CommunityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "mlets.web.core.middleware.MembershipMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "django_htmx.middleware.HtmxMiddleware",
]

ROOT_URLCONF = "mlets.web.config.urls"
WSGI_APPLICATION = "mlets.web.config.wsgi.application"
ASGI_APPLICATION = "mlets.web.config.asgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "mlets.web.core.context_processors.community_context",
            ],
        },
    },
]

# ---------------------------------------------------------------------
# Database
#
# The domain tables are created by db/schema.sql, not by Django migrations.
# Django's own tables (auth, admin, sessions) are created by `migrate`.
# ---------------------------------------------------------------------

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": env("POSTGRES_DB", "mlets"),
        "USER": env("POSTGRES_USER", "mlets"),
        "PASSWORD": env("POSTGRES_PASSWORD", "mlets"),
        "HOST": env("POSTGRES_HOST", "localhost"),
        "PORT": env("POSTGRES_PORT", "5432"),
        # The connection time zone. UTC is the normal production choice; a
        # server whose timezone data lacks UTC can be set to GMT.
        "TIME_ZONE": env("POSTGRES_TIME_ZONE", "UTC"),
        "CONN_MAX_AGE": int(env("POSTGRES_CONN_MAX_AGE", "60") or 60),
        "ATOMIC_REQUESTS": False,  # postings manage their own transactions
    }
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
AUTH_USER_MODEL = "core.User"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
     "OPTIONS": {"min_length": 12}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
    "django.contrib.auth.hashers.ScryptPasswordHasher",
]

LOGIN_URL = "/login/"
LOGIN_REDIRECT_URL = "/"
LOGOUT_REDIRECT_URL = "/login/"

# ---------------------------------------------------------------------
# Internationalisation
# ---------------------------------------------------------------------

LANGUAGE_CODE = "en-gb"
TIME_ZONE = env("TIME_ZONE", "UTC")
USE_I18N = True
USE_TZ = True

# ---------------------------------------------------------------------
# Static files
# ---------------------------------------------------------------------

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {
        "BACKEND": (
            "django.contrib.staticfiles.storage.StaticFilesStorage"
            if DEBUG or TESTING
            else "whitenoise.storage.CompressedManifestStaticFilesStorage"
        )
    },
}
MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"

# ---------------------------------------------------------------------
# Email
# ---------------------------------------------------------------------

EMAIL_BACKEND = env(
    "EMAIL_BACKEND", "django.core.mail.backends.console.EmailBackend"
)
EMAIL_HOST = env("EMAIL_HOST", "")
EMAIL_PORT = int(env("EMAIL_PORT", "587") or 587)
EMAIL_HOST_USER = env("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = env_bool("EMAIL_USE_TLS", True)
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", "no-reply@example.org")
# The community's system address: failed sends and bounces are reported here.
MLETS_SYSTEM_EMAIL = env("MLETS_SYSTEM_EMAIL", DEFAULT_FROM_EMAIL)
# Close Period End sends the statement batch after the period is committed.
MLETS_SEND_STATEMENTS_ON_CLOSE = env_bool("MLETS_SEND_STATEMENTS_ON_CLOSE", True)
# Bounce polling. Leave MLETS_IMAP_HOST empty to disable the command.
MLETS_IMAP_HOST = env("MLETS_IMAP_HOST", "")
MLETS_IMAP_PORT = int(env("MLETS_IMAP_PORT", "993") or 993)
MLETS_IMAP_USER = env("MLETS_IMAP_USER", "")
MLETS_IMAP_PASSWORD = env("MLETS_IMAP_PASSWORD", "")
MLETS_IMAP_MAILBOX = env("MLETS_IMAP_MAILBOX", "INBOX")

# ---------------------------------------------------------------------
# Backups
#
# A backup runs before a sign-out completes. `pg_dump` must be on PATH (or
# named by MLETS_PG_DUMP); the dump is custom-format so `pg_restore` can read
# it. The last MLETS_BACKUP_KEEP successful backups are kept.
# ---------------------------------------------------------------------

MLETS_BACKUP_ON_LOGOUT = env_bool("MLETS_BACKUP_ON_LOGOUT", True)
MLETS_BACKUP_DIR = env("MLETS_BACKUP_DIR", str(BASE_DIR / "backups"))
MLETS_BACKUP_KEEP = int(env("MLETS_BACKUP_KEEP", "30") or 30)
MLETS_PG_DUMP = env("MLETS_PG_DUMP", "pg_dump")


# ---------------------------------------------------------------------
# mlets
# ---------------------------------------------------------------------

# The domain schema, applied by `manage.py apply_domain_schema`.
MLETS_SCHEMA_FILE = BASE_DIR / "db" / "schema.sql"

# The deployment serves a single community, but the schema is multi-community
# by design. Set the slug of the community this deployment administers.
MLETS_COMMUNITY_SLUG = env("MLETS_COMMUNITY_SLUG", "")

# `single` uses MLETS_COMMUNITY_SLUG and redirects / to its /c/<slug>/ path.
# `multi` shows a community chooser after sign-in and requires /c/<slug>/.
MLETS_DEPLOYMENT_MODE = env("MLETS_DEPLOYMENT_MODE", "single")
if MLETS_DEPLOYMENT_MODE not in {"single", "multi"}:
    raise ImproperlyConfigured(
        "MLETS_DEPLOYMENT_MODE must be 'single' or 'multi'."
    )

# WebAuthn. The relying-party ID is the registrable domain; leave it empty to
# use the request host. One RP ID serves every community, because communities
# are path-based on the same origin.
MLETS_RP_ID = env("MLETS_RP_ID", "")
MLETS_RP_NAME = env("MLETS_RP_NAME", "mlets")
MLETS_RECOVERY_HOURS = int(env("MLETS_RECOVERY_HOURS", "24") or 24)
# Bump this when the PWA's static assets change; the service worker is
# cache-first, so a new value is what makes an installed app pick up the new
# stylesheet and script.
MLETS_ASSET_VERSION = env("MLETS_ASSET_VERSION", "2026-12-13-1")

TEST_RUNNER = "mlets.web.config.test_runner.MletsTestRunner"
