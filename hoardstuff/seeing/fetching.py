"""Gets the model that a plugin names, once: the half that looks at pictures, and the one that reads where that is
wanted. It comes a piece at a time, and what came is kept in the data folder, so a slow line, a restart or a dropped
connection costs one piece. A new model needs a new name."""

import hashlib
import json
import logging
import time
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from urllib.parse import urlsplit

from django.conf import settings
from django.utils.translation import gettext as _
from django.utils.translation import gettext_noop

from hoardstuff import needs, siteconfig
from hoardstuff.lookup.http import SourceError, body_of, getting, reaching, user_agent
from hoardstuff.plugins import running

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Model:
    """One half of a model, as a part of a file on another server. The plugin says it in its plugin.json."""

    name: str
    address: str
    # Where our half is in the file, and what that has to be: first the half that looks, then the one that reads.
    start: int
    size: int
    sha256: str
    share: float  # of what is downloaded, that stays on the disk
    works: int  # megabytes of memory on top of that while it is used
    reads: bool = False
    resting: int = 0  # bytes of ours that hardly come into memory: the numbers of the pieces that a phrase hasn't

    @property
    def needs(self) -> needs.Needs:
        return needs.model(self.size, self.share, self.works * needs.MB, self.resting)

    @property
    def file_here(self) -> Path:
        return folder() / f"{self.name}.bin"

    @property
    def part(self) -> Path:
        return folder() / f"{self.name}.part"

    @property
    def have(self) -> int:
        """How much of it was downloaded."""
        return self.part.stat().st_size if self.part.exists() else 0

    def fits(self) -> bool:
        """Whether there is room for it, or it is here already."""
        return self.file_here.exists() or self.needs.fits(self.have)


@cache
def _halves(reads: bool) -> dict[str, Model]:
    sees = running.sight().spec["sees"]
    return {
        size: Model(**halves["reads" if reads else "looks"], reads=reads, share=sees["kept"], works=sees["works"])
        for size, halves in sees["models"].items()
    }


def models() -> dict[str, Model]:
    """By what the setting "keywords_model" has. They are the same kind of model, and only differ in size."""
    return _halves(False)


def readers() -> dict[str, Model]:
    """The other half of each, which reads a phrase. Only wanted where people may search for any."""
    return _halves(True)


PIECE = 4 * 1024 * 1024
AGAIN = 60 * 60  # seconds to wait after it failed. After another file than expected it waits for someone to ask
WRONG = gettext_noop("What was downloaded isn't the model.")
FULL = gettext_noop("There isn't enough room on the disk.")
AWAY = gettext_noop("The download was interrupted.")


def chosen() -> Model:
    return models()[siteconfig.get("keywords_model")]


def reader() -> Model:
    return readers()[siteconfig.get("keywords_model")]


def folder() -> Path:
    return settings.DATA_DIR / "models"


def ready(model: Model | None = None) -> Path | None:
    """The model that looks, or this one, if it is here."""
    file = (model or chosen()).file_here
    return file if file.exists() else None


def opened(file: Path):
    """What is in it, as numbers up to 255. Only what is used of it is read."""
    from hoardstuff.numbers import np

    return np.memmap(file, np.uint8, "r")


def percent(model: Model | None = None) -> int:
    model = model or chosen()
    return min(99, model.have * 100 // model.size)


def problem(model: Model | None = None) -> str:
    """Why the last try failed, for whoever runs the server."""
    return _(found) if (found := _trouble(model or chosen()).get("why")) else ""


def waits(model: Model | None = None) -> bool:
    """Whether it only tries again when someone asks."""
    return _trouble(model or chosen()).get("why") == WRONG


def _trouble(model: Model) -> dict:
    try:
        return json.loads((folder() / f"{model.name}.problem").read_text())
    except FileNotFoundError, ValueError:
        return {}


def retry() -> None:
    for model in (chosen(), reader()):
        (folder() / f"{model.name}.problem").unlink(missing_ok=True)


def _failed(why: str, model: Model | None = None) -> None:
    (folder() / f"{(model or chosen()).name}.problem").write_text(json.dumps({"why": why, "at": time.time()}))


def _piece(address: str, start: int, end: int) -> bytes:
    headers = {"User-Agent": user_agent(), "Range": f"bytes={start}-{end - 1}"}
    with reaching(urlsplit(address).hostname), getting(address, headers, (5, 30)) as answer:
        if answer.status_code != 206:
            raise SourceError(f"answered {answer.status_code}", answer.status_code)
        found = body_of(answer, end - start, within=120)
    if len(found) != end - start:
        raise SourceError("broke off")
    return found


def fetch(until: float, wanted: Model | None = None) -> Path | None:
    """Goes on with the download until this moment, by time.monotonic(). Gives the model once it is all here."""
    wanted = wanted or chosen()
    if done := ready(wanted):
        return done
    failed = _trouble(wanted)
    if failed and (waits(wanted) or time.time() - failed["at"] < AGAIN):
        return None
    folder().mkdir(mode=0o700, exist_ok=True)
    part, new, have = wanted.part, folder() / f"{wanted.name}.new", wanted.have
    if not wanted.fits():
        return _failed(FULL, wanted)
    try:
        with part.open("ab") as out:
            while have < wanted.size:
                if time.monotonic() > until:
                    return None
                end = min(have + PIECE, wanted.size)
                have += out.write(_piece(wanted.address, wanted.start + have, wanted.start + end))
                out.flush()
        with part.open("rb") as file:
            if hashlib.file_digest(file, "sha256").hexdigest() != wanted.sha256:
                raise ValueError("another file than expected")
        pieces = _pieces() if wanted.reads else None
        with new.open("wb") as out:
            running.sight().feature.convert(opened(part), out, wanted.reads, pieces)
    except SourceError:
        return _failed(AWAY, wanted)
    except OSError:
        return _failed(FULL, wanted)
    except Exception:  # whatever the plugin makes of it
        log.exception("what was downloaded for %s can't be used", wanted.name)
        part.unlink()
        return _failed(WRONG, wanted)
    done = new.rename(wanted.file_here)
    for old in folder().iterdir():  # the download, and other models
        if not old.name.startswith((f"{chosen().name}.", f"{reader().name}.")) or old == part:
            old.unlink()
    return done


def _pieces() -> bytes:
    """The pieces of words that a model knows, which are the same for all of them."""
    file = running.sight().spec["sees"]["pieces"]
    found = _piece(file["address"], 0, file["size"])
    if hashlib.sha256(found).hexdigest() != file["sha256"]:
        raise ValueError("other pieces than expected")
    return found


def forget_reader() -> None:
    """Gives back the room of what is only for searching for any phrase, once that is off."""
    if folder().exists():
        for old in folder().glob("*-reads.*"):
            old.unlink()
