"""Gets the model from Google, once: the half that looks at pictures, a piece at a time. What came is kept in the
data folder, so a slow line, a restart or a dropped connection costs one piece. A new model needs a new NAME."""

import hashlib
import json
import shutil
import time
from pathlib import Path

import requests
from django.conf import settings
from django.utils.translation import gettext as _
from django.utils.translation import gettext_noop

from hoardstuff.lookup.http import SourceError, body_of, reaching, user_agent

NAME = "siglip2-b32-256"
ADDRESS = "https://storage.googleapis.com/big_vision/siglip2/siglip2_b32_256.npz"
# The half we need is at the start of the file. This is how long that is, and what it has to be.
SIZE = 378_218_220
SHA256 = "5618c8f6c957424ca431a9ce7478aad63ea9569a148d4c54f0a91588b2f76874"
PIECE = 4 * 1024 * 1024
ROOM = 700 * 1024 * 1024  # free on the disk for it to start: the download, what is made of it, and some to spare
AGAIN = 60 * 60  # seconds to wait after it failed. After another file than expected it waits for someone to ask
WRONG = gettext_noop("What was downloaded isn't the model.")
FULL = gettext_noop("There isn't enough room on the disk.")
AWAY = gettext_noop("The download was interrupted.")


def folder() -> Path:
    return settings.DATA_DIR / "models"


def ready() -> Path | None:
    """The model, if it is here."""
    file = folder() / f"{NAME}.bin"
    return file if file.exists() else None


def _part() -> Path:
    return folder() / f"{NAME}.part"


def percent() -> int:
    try:
        return min(99, _part().stat().st_size * 100 // SIZE)
    except FileNotFoundError:
        return 0


def problem() -> str:
    """Why the last try failed, for whoever runs the server."""
    return _(found) if (found := _trouble().get("why")) else ""


def waits() -> bool:
    """Whether it only tries again when someone asks."""
    return _trouble().get("why") == WRONG


def _trouble() -> dict:
    try:
        found = json.loads((folder() / "problem.json").read_text())
    except FileNotFoundError, ValueError:
        return {}
    return found if found["model"] == NAME else {}


def retry() -> None:
    (folder() / "problem.json").unlink(missing_ok=True)


def _failed(why: str) -> None:
    (folder() / "problem.json").write_text(json.dumps({"model": NAME, "why": why, "at": time.time()}))


def _piece(start: int) -> bytes:
    end = min(start + PIECE, SIZE)
    headers = {"User-Agent": user_agent(), "Range": f"bytes={start}-{end - 1}"}
    with reaching("Google"), requests.get(ADDRESS, headers=headers, timeout=(5, 30), stream=True) as answer:
        if answer.status_code != 206:
            raise SourceError(f"answered {answer.status_code}", answer.status_code)
        found = body_of(answer, end - start, within=120)
    if len(found) != end - start:
        raise SourceError("broke off")
    return found


def fetch(until: float) -> Path | None:
    """Goes on with the download until this moment, by time.monotonic(). Gives the model once it is all here."""
    if done := ready():
        return done
    failed = _trouble()
    if failed and (waits() or time.time() - failed["at"] < AGAIN):
        return None
    folder().mkdir(mode=0o700, exist_ok=True)
    part, new = _part(), folder() / f"{NAME}.new"
    have = part.stat().st_size if part.exists() else 0
    if shutil.disk_usage(folder()).free < ROOM - have:
        return _failed(FULL)
    try:
        with part.open("ab") as out:
            while have < SIZE:
                if time.monotonic() > until:
                    return None
                have += out.write(_piece(have))
                out.flush()
        from . import model  # only now, since it needs numpy, which takes memory that most workers never use

        with part.open("rb") as file:
            if hashlib.file_digest(file, "sha256").hexdigest() != SHA256:
                raise model.BadModel("another file than expected")
        model.convert(part, new)
    except SourceError:
        return _failed(AWAY)
    except OSError:
        return _failed(FULL)
    except ValueError:  # BadModel, or numpy that can't make sense of it
        part.unlink()
        return _failed(WRONG)
    done = new.rename(folder() / f"{NAME}.bin")
    for old in folder().iterdir():  # the download, and models from before an update
        if old != done:
            old.unlink()
    return done
