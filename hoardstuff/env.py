"""Reads configuration from HOARDSTUFF_* environment variables."""

import os
import secrets
from pathlib import Path
from urllib.parse import parse_qsl, unquote, urlsplit

PREFIX = "HOARDSTUFF_"


class ConfigError(Exception):
    pass


def get(name: str, default: str = "") -> str:
    """HOARDSTUFF_<name>, or the contents of the file HOARDSTUFF_<name>_FILE names (Docker secrets).
    An empty variable counts as not set, since Compose passes unset ones on as empty."""
    if path := os.environ.get(f"{PREFIX}{name}_FILE"):
        try:
            return Path(path).read_text().strip()
        except OSError as exc:
            raise ConfigError(f"{PREFIX}{name}_FILE: cannot read {path}: {exc.strerror}") from exc
    return os.environ.get(f"{PREFIX}{name}", "").strip() or default


def flag(name: str, default: bool = False) -> bool:
    value = get(name).lower()
    return value in ("1", "true", "yes", "on") if value else default


def number(name: str, default: int) -> int:
    value = get(name)
    if not value:
        return default
    try:
        return int(value)
    except ValueError as exc:
        raise ConfigError(f"{PREFIX}{name} must be a whole number, not {value!r}") from exc


def secret_key(data_dir: Path) -> str:
    """The configured key, or one made on first start and kept in the data folder."""
    if key := get("SECRET_KEY"):
        return key
    path = data_dir / "secret_key"
    if not path.exists():
        data_dir.mkdir(parents=True, exist_ok=True)
        try:
            with open(path, "x", opener=lambda p, flags: os.open(p, flags, 0o600)) as out:
                out.write(secrets.token_urlsafe(50))
        except FileExistsError:
            pass
    return path.read_text().strip()


CHOSEN_DATABASE = "database_url"


def database_address(data_dir: Path) -> str:
    """Where the database is: what the container says, or else what was chosen when HoardStuff was set up.
    Nothing means SQLite. The choice is a file in the data folder, since it can't be in the database itself."""
    if address := get("DATABASE_URL"):
        return address
    try:
        return (data_dir / CHOSEN_DATABASE).read_text().strip()
    except FileNotFoundError:
        return ""


def database(url: str, data_dir: Path) -> dict:
    """Django's settings for a database address such as postgres://user:password@host:5432/name."""
    if not url:
        return {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": data_dir / "hoardstuff.db",
            "CONN_MAX_AGE": 60,  # opening it reads the whole layout, which takes longer than most questions
            "OPTIONS": {
                "transaction_mode": "IMMEDIATE",
                "timeout": 20,
                "init_command": "PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;",
            },
        }
    parts = urlsplit(url)
    engines = {
        "postgres": "django.db.backends.postgresql",
        "postgresql": "django.db.backends.postgresql",
        "mariadb": "django.db.backends.mysql",
        "mysql": "django.db.backends.mysql",
    }
    name = unquote(parts.path.lstrip("/"))
    if parts.scheme not in engines or not name:
        # The address holds a password, so it stays out of the message.
        raise ConfigError(f"{PREFIX}DATABASE_URL must look like postgres://… or mariadb://user:password@host/name")
    engine = engines[parts.scheme]
    options: dict = dict(parse_qsl(parts.query))
    if engine.endswith("mysql"):
        options = {"charset": "utf8mb4", "init_command": "SET sql_mode='STRICT_TRANS_TABLES'", **options}
    return {
        "ENGINE": engine,
        "NAME": name,
        "USER": unquote(parts.username or ""),
        "PASSWORD": unquote(parts.password or ""),
        "HOST": parts.hostname or "",
        "PORT": str(parts.port or ""),
        "CONN_MAX_AGE": 60,
        "CONN_HEALTH_CHECKS": True,
        "OPTIONS": options,
    }
