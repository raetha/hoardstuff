"""Gets the model from Google, once: the half that looks at pictures, a piece at a time. What came is kept in the
data folder, so a slow line, a restart or a dropped connection costs one piece. A new model needs a new name."""

import hashlib
import json
import time
from dataclasses import dataclass
from pathlib import Path

from django.conf import settings
from django.utils.translation import gettext as _
from django.utils.translation import gettext_noop

from hoardstuff import needs, siteconfig
from hoardstuff.lookup.http import SourceError, body_of, getting, reaching, user_agent

ADDRESS = "https://storage.googleapis.com/big_vision/siglip2/{}.npz"


@dataclass(frozen=True)
class Model:
    name: str
    file: str  # at Google
    # The half we need is at the start of the file. This is how long that is, and what it has to be.
    size: int
    sha256: str

    @property
    def needs(self) -> needs.Needs:
        return needs.model(self.size)

    @property
    def file_here(self) -> Path:
        return folder() / f"{self.name}.bin"

    def fits(self) -> bool:
        """Whether there is room for it, or it is here already."""
        part = folder() / f"{self.name}.part"
        return self.file_here.exists() or self.needs.fits(part.stat().st_size if part.exists() else 0)


# By what the setting "keywords_model" has. They are the same kind of model, and only differ in size.
MODELS = {
    "small": Model(
        "siglip2-b32-256", "siglip2_b32_256", 378_218_220,
        "5618c8f6c957424ca431a9ce7478aad63ea9569a148d4c54f0a91588b2f76874",
    ),
    "medium": Model(
        "siglip2-b16-256", "siglip2_b16_256", 371_729_962,
        "ef608bce500e252a34ff2fb8b6b3e2ec102245c693c53b1ef84ab665c0dac6c7",
    ),
    "large": Model(
        "siglip2-so400m16-256", "siglip2_so400m16_256", 1_711_561_002,
        "9944a94e9276d5ec6c8975449ef6c73db50cca825ee38ec53e941d3e2df08f15",
    ),
}  # fmt: skip
PIECE = 4 * 1024 * 1024
AGAIN = 60 * 60  # seconds to wait after it failed. After another file than expected it waits for someone to ask
WRONG = gettext_noop("What was downloaded isn't the model.")
FULL = gettext_noop("There isn't enough room on the disk.")
AWAY = gettext_noop("The download was interrupted.")


def chosen() -> Model:
    return MODELS[siteconfig.get("keywords_model")]


def folder() -> Path:
    return settings.DATA_DIR / "models"


def ready() -> Path | None:
    """The model, if it is here."""
    file = chosen().file_here
    return file if file.exists() else None


def _part() -> Path:
    return folder() / f"{chosen().name}.part"


def percent() -> int:
    try:
        return min(99, _part().stat().st_size * 100 // chosen().size)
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
    return found if found["model"] == chosen().name else {}


def retry() -> None:
    (folder() / "problem.json").unlink(missing_ok=True)


def _failed(why: str) -> None:
    (folder() / "problem.json").write_text(json.dumps({"model": chosen().name, "why": why, "at": time.time()}))


def _piece(model: Model, start: int) -> bytes:
    end = min(start + PIECE, model.size)
    headers = {"User-Agent": user_agent(), "Range": f"bytes={start}-{end - 1}"}
    with reaching("Google"), getting(ADDRESS.format(model.file), headers, (5, 30)) as answer:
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
    wanted = chosen()
    part, new = _part(), folder() / f"{wanted.name}.new"
    have = part.stat().st_size if part.exists() else 0
    if not wanted.fits():
        return _failed(FULL)
    try:
        with part.open("ab") as out:
            while have < wanted.size:
                if time.monotonic() > until:
                    return None
                have += out.write(_piece(wanted, have))
                out.flush()
        from . import model  # only now, since it needs numpy, which takes memory that most workers never use

        with part.open("rb") as file:
            if hashlib.file_digest(file, "sha256").hexdigest() != wanted.sha256:
                raise model.BadModel("another file than expected")
        model.convert(part, new)
    except SourceError:
        return _failed(AWAY)
    except OSError:
        return _failed(FULL)
    except ValueError:  # BadModel, or numpy that can't make sense of it
        part.unlink()
        return _failed(WRONG)
    done = new.rename(wanted.file_here)
    for old in folder().iterdir():  # the download, and other models
        if old != done:
            old.unlink()
    return done
