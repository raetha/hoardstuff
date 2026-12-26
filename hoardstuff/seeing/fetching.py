"""Gets the model from Google, once: the half that looks at pictures, and the one that reads where that is wanted. It
comes a piece at a time, and what came is kept in the data folder, so a slow line, a restart or a dropped connection
costs one piece. A new model needs a new name."""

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
    """One half of a model, as a part of Google's file."""

    name: str
    file: str  # at Google
    # Where our half is in the file, and what that has to be: first the half that looks, then the one that reads.
    size: int
    sha256: str
    start: int = 0
    reads: bool = False
    resting: int = 0  # bytes of ours that hardly come into memory: the numbers of the pieces that a phrase hasn't

    @property
    def needs(self) -> needs.Needs:
        return needs.model(self.size, self.resting)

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
# The other half of each, which reads a phrase. Only wanted where people may search for any.
READERS = {
    "small": Model(
        "siglip2-b32-256-reads", "siglip2_b32_256", 1_129_220_185,
        "90487cfb04d64a934e35ed1a448e7ad3c0dd6d2d933863eff7433c36a0ed9527", 378_218_220, True, 256_000 * 768,
    ),
    "medium": Model(
        "siglip2-b16-256-reads", "siglip2_b16_256", 1_129_220_379,
        "28ab467ac98f3a54a93f1af98439dece7a880e4f28d31c39ef77a726ed488366", 371_729_962, True, 256_000 * 768,
    ),
    "large": Model(
        "siglip2-so400m16-256-reads", "siglip2_so400m16_256", 2_831_136_987,
        "678b8ab84c71040272f4b796e7f37d1f54e4596671c033e379e476d7dee5f2dc", 1_711_561_002, True, 256_000 * 1152,
    ),
}  # fmt: skip
# The pieces of words that it knows, which are the same for all of them.
PIECES = "https://storage.googleapis.com/big_vision/gemma_tokenizer.model"
PIECES_SIZE, PIECES_SHA256 = 4_241_111, "6969e64047744a44bb3abfb5c50f8de0f7ed8b571d5444426ef931f651d1a0ef"
PIECE = 4 * 1024 * 1024
AGAIN = 60 * 60  # seconds to wait after it failed. After another file than expected it waits for someone to ask
WRONG = gettext_noop("What was downloaded isn't the model.")
FULL = gettext_noop("There isn't enough room on the disk.")
AWAY = gettext_noop("The download was interrupted.")


def chosen() -> Model:
    return MODELS[siteconfig.get("keywords_model")]


def reader() -> Model:
    return READERS[siteconfig.get("keywords_model")]


def folder() -> Path:
    return settings.DATA_DIR / "models"


def ready(model: Model | None = None) -> Path | None:
    """The model that looks, or this one, if it is here."""
    file = (model or chosen()).file_here
    return file if file.exists() else None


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
    with reaching("Google"), getting(address, headers, (5, 30)) as answer:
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
    address = ADDRESS.format(wanted.file)
    try:
        with part.open("ab") as out:
            while have < wanted.size:
                if time.monotonic() > until:
                    return None
                end = min(have + PIECE, wanted.size)
                have += out.write(_piece(address, wanted.start + have, wanted.start + end))
                out.flush()
        from . import model  # only now, since it needs numpy, which takes memory that most workers never use

        with part.open("rb") as file:
            if hashlib.file_digest(file, "sha256").hexdigest() != wanted.sha256:
                raise model.BadModel("another file than expected")
        if wanted.reads:
            from . import reading

            model.convert(part, new, "txt", reading.pieces_of(_pieces()))
        else:
            model.convert(part, new)
    except SourceError:
        return _failed(AWAY, wanted)
    except OSError:
        return _failed(FULL, wanted)
    except ValueError:  # BadModel, or numpy that can't make sense of it
        part.unlink()
        return _failed(WRONG, wanted)
    done = new.rename(wanted.file_here)
    for old in folder().iterdir():  # the download, and other models
        if not old.name.startswith((f"{chosen().name}.", f"{reader().name}.")) or old == part:
            old.unlink()
    return done


def _pieces() -> bytes:
    found = _piece(PIECES, 0, PIECES_SIZE)
    if hashlib.sha256(found).hexdigest() != PIECES_SHA256:
        raise ValueError("other pieces than expected")
    return found


def forget_reader() -> None:
    """Gives back the room of what is only for searching for any phrase, once that is off."""
    if folder().exists():
        for old in folder().glob("*-reads.*"):
            old.unlink()
