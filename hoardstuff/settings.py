import os
from pathlib import Path

import pymysql
from django.utils.csp import CSP

from hoardstuff import env, languages

# PyMySQL stands in for mysqlclient, which has no wheels and would need a compiler in the image.
# Django checks the driver's version, so PyMySQL reports the one whose interface it matches.
pymysql.version_info = (2, 2, 7, "final", 0)
pymysql.install_as_MySQLdb()

PACKAGE = Path(__file__).resolve().parent
BASE_DIR = PACKAGE.parent
DATA_DIR = Path(env.get("DATA_DIR", str(BASE_DIR / "data")))
# Best on another disk than the data folder, which it is in unless a place is named.
BACKUPS_DIR = Path(env.get("BACKUPS_DIR", str(DATA_DIR / "backups")))
# Other people's plugins. Apart from the data folder, so that nothing the app writes there is ever run.
PLUGINS_DIR = Path(env.get("PLUGINS_DIR", "/plugins"))

DEBUG = env.flag("DEBUG")
SECRET_KEY = env.secret_key(DATA_DIR)

ALLOWED_HOSTS = [h.strip() for h in env.get("ALLOWED_HOSTS", "*").split(",") if h.strip()]

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "hoardstuff.accounts",
    "hoardstuff.siteconfig",
    "hoardstuff.sso",
    "hoardstuff.https",
    "hoardstuff.groups",
    "hoardstuff.inventory",
    "hoardstuff.files",
    "hoardstuff.seeing",
    "hoardstuff.scans",
    "hoardstuff.lists",
    "hoardstuff.wishes",
    "hoardstuff.lending",
    "hoardstuff.bundles",
    "hoardstuff.decks",
    "hoardstuff.notices",
    "hoardstuff.connections",
    "hoardstuff.jobs",
    "hoardstuff.backups",
    "hoardstuff.tracking",
    "hoardstuff.importing",
    "hoardstuff.market",
    "hoardstuff.api",
]
MIDDLEWARE = [
    # First: everything after it relies on who a request is from and whether it came over https.
    "hoardstuff.https.middleware.FrontDoorMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.csp.ContentSecurityPolicyMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "hoardstuff.api.tokens.TokenMiddleware",
    "hoardstuff.languages.LanguageMiddleware",
    "hoardstuff.accounts.middleware.DeviceMiddleware",
    "hoardstuff.clock.ClockMiddleware",
    "hoardstuff.accounts.middleware.BodyLimitMiddleware",
    "hoardstuff.accounts.middleware.PlainTextMiddleware",
    "hoardstuff.accounts.middleware.FirstRunMiddleware",
    "hoardstuff.connections.middleware.AskerMiddleware",
    "hoardstuff.accounts.middleware.TwoStepMiddleware",
    "hoardstuff.accounts.middleware.AddressMiddleware",
    "hoardstuff.accounts.middleware.SignedInMiddleware",
    "hoardstuff.extras.middleware.ExtrasMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "hoardstuff.together.ClashMiddleware",
    # Last, so that it only sees what the pages themselves answer.
    "hoardstuff.popups.PopupMiddleware",
]
CSRF_FAILURE_VIEW = "hoardstuff.https.views.form_refused"
ROOT_URLCONF = "hoardstuff.urls"
WSGI_APPLICATION = "hoardstuff.wsgi.application"
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [PACKAGE / "templates"],
        "APP_DIRS": False,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.template.context_processors.i18n",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "hoardstuff.siteconfig.context",
            ],
            "builtins": [
                "django.templatetags.static",
                "django.templatetags.i18n",
                "hoardstuff.clock",
                "hoardstuff.extras.tags",
                "hoardstuff.inventory.history",
                "hoardstuff.inventory.machines",
                "hoardstuff.inventory.wording",
                "hoardstuff.plugins.marks",
            ],
        },
    }
]

DATABASE_ADDRESS = env.database_address(DATA_DIR)
DATABASES = {"default": env.database(DATABASE_ADDRESS, DATA_DIR)}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# "default" holds lookup answers and the pace of outside requests, "guesses" the wrong passwords. Several workers
# need the shared one to agree on those.
SHARED_CACHE = bool(_redis := env.get("REDIS_URL"))
if SHARED_CACHE:
    _cache = {
        "BACKEND": "django.core.cache.backends.redis.RedisCache",
        "LOCATION": _redis,
        "KEY_PREFIX": "hoardstuff",
    }
    CACHES = {"default": _cache, "guesses": {**_cache, "KEY_PREFIX": "hoardstuff-guesses"}}
    SESSION_ENGINE = "django.contrib.sessions.backends.cached_db"
else:
    CACHES = {
        name: {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": name,
            "OPTIONS": {"MAX_ENTRIES": most},
        }
        for name, most in (("default", 2000), ("guesses", 100_000))
    }

AUTH_USER_MODEL = "accounts.User"
LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "home"
LOGOUT_REDIRECT_URL = "login"
SESSION_COOKIE_AGE = 60 * 60 * 24 * 60
# The first is for new passwords, and for older ones from the next time someone types theirs. Scrypt takes memory for
# each guess, which the graphics cards that guess passwords are short of.
PASSWORD_HASHERS = [f"django.contrib.auth.hashers.{name}PasswordHasher" for name in ("Scrypt", "PBKDF2")]
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": f"django.contrib.auth.password_validation.{name}"}
    for name in ("UserAttributeSimilarityValidator", "MinimumLengthValidator", "CommonPasswordValidator")
]

LANGUAGE_CODE = languages.OURS
LOCALE_PATHS = [PACKAGE / "locale"]
LANGUAGES = languages.found(LOCALE_PATHS[0])
# Until someone picks another under Server settings, or for themselves (clock.py)
TIME_ZONE = os.environ.get("TZ") or "UTC"
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = Path(env.get("STATIC_ROOT", str(BASE_DIR / "staticfiles")))
STATICFILES_DIRS = [PACKAGE / "static"]
MEDIA_ROOT = DATA_DIR / "media"
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {
        "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"
        if DEBUG
        else "whitenoise.storage.CompressedManifestStaticFilesStorage"
    },
}
DATA_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024
DATA_UPLOAD_MAX_NUMBER_FIELDS = 4000  # a list of 3000 things to tick, when someone brings one in

SECURE_CSP = {
    "default-src": [CSP.SELF],
    # Lookup results show the source's own cover before it is saved here.
    "img-src": [CSP.SELF, "data:", "https:"],
    "style-src": [CSP.SELF],
    "style-src-attr": [CSP.UNSAFE_INLINE],
    "object-src": [CSP.NONE],
    "base-uri": [CSP.NONE],
    "form-action": [CSP.SELF],
    "frame-ancestors": [CSP.NONE],
}
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"plain": {"format": "%(asctime)s %(levelname)s %(name)s: %(message)s"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "plain"}},
    "root": {"handlers": ["console"], "level": env.get("LOG_LEVEL", "INFO").upper()},
}
