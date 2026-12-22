"""The real settings with a throwaway data folder. HOARDSTUFF_DATABASE_URL picks another database."""

import os
import tempfile

os.environ["HOARDSTUFF_DATA_DIR"] = tempfile.mkdtemp(prefix="hoardstuff-test-")
for name in ("TMDB_KEY", "BGG_TOKEN", "GOOGLE_BOOKS_KEY", "LOOKUP_CONTACT", "SITE_NAME", "CURRENCY", "OPEN_SIGNUP"):
    os.environ.pop(f"HOARDSTUFF_{name}", None)

from hoardstuff.settings import *  # noqa: E402, F403

STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
