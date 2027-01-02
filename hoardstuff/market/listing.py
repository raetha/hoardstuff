"""The marketplace's list: every package it has, each with its versions and where those are.

It is one file, made and signed by the marketplace's workflow with each release: the signature on the first line, and
JSON after it. The last one is kept in the data folder, so the pages never wait for the internet."""

import json
import logging
from dataclasses import dataclass, field
from functools import lru_cache

import requests
from django.utils.dateparse import parse_datetime
from django.utils.translation import gettext as _

from hoardstuff import TESTS, VERSION
from hoardstuff.lookup.http import SourceError, getting, reaching, read
from hoardstuff.packages import catalogs_in, checking, icons, installed, po, signing

log = logging.getLogger(__name__)
HOME = "https://github.com/raetha/hoardstuff-marketplace/releases/"
ADDRESS = f"{HOME}download/testing/list.txt" if TESTS else f"{HOME}latest/download/list.txt"
FILE = "list.txt"
FORMAT = 1
MOST = 5 * 1024 * 1024


@dataclass(frozen=True)
class Version:
    number: str
    address: str
    size: int
    needs: str = "0.0.0"  # the first HoardStuff that it works with
    changes: str = ""

    @property
    def fits(self) -> bool:
        return installed.number(self.needs) <= installed.number(VERSION)


@dataclass(frozen=True)
class Listed:
    section: str
    spec: dict  # what its newest version says, without what only matters once it is here
    versions: tuple[Version, ...]  # the newest first
    icon: icons.Icon = ()
    locale: dict[str, po.Catalog] = field(default_factory=dict)  # of its name and what it is about

    @property
    def newest(self) -> Version | None:
        """The newest that works with this HoardStuff."""
        return next((one for one in self.versions if one.fits), None)

    def catalogs(self, language: str) -> tuple[po.Catalog, ...]:
        return catalogs_in(self.locale, language)


@dataclass(frozen=True)
class Listing:
    number: int = 0  # goes up with each, so that nobody can give us an old one as new
    made: str = ""
    packages: dict[str, Listed] = field(default_factory=dict)

    @property
    def made_at(self):
        return parse_datetime(self.made) if self.made else None


def _locale(one: dict) -> dict[str, po.Catalog]:
    """What the list says of a package in other languages."""
    return {
        language: po.Catalog({("", str(word)): (str(said),) for word, said in words.items()})
        for language, words in one.get("locale", {}).items()
    }


def _read(content: bytes) -> Listing:
    """Raises NotSigned, or ValueError for one that this version of HoardStuff doesn't understand."""
    signature, _line, said = content.partition(b"\n")
    signing.check(signing.LIST, said, signature)
    found = json.loads(said)
    if found["format"] != FORMAT:
        raise ValueError("in another format")
    packages = {}
    for key, one in found["packages"].items():
        versions = [
            Version(v["version"], v["address"], v["size"], v.get("hoardstuff", "0.0.0"), v.get("changes", ""))
            for v in one["versions"]
        ]
        if one["section"] not in checking.SECTIONS or any(not v.address.startswith(HOME) for v in versions):
            raise ValueError(f"something odd about {key}")
        versions.sort(key=lambda v: installed.number(v.number), reverse=True)
        icon = icons.known(one["icon"]) if "icon" in one else ()
        packages[key] = Listed(one["section"], one["spec"], tuple(versions), icon, _locale(one))
    return Listing(int(found["number"]), str(found["made"]), packages)


@lru_cache(maxsize=1)
def _kept(changed_at: int) -> Listing:
    try:
        return _read((installed.root() / FILE).read_bytes())
    except (signing.NotSigned, ValueError, LookupError, TypeError, AttributeError) as exc:
        log.warning("the marketplace's list can't be used: %s", exc)
        return Listing()


def latest() -> Listing:
    """The last list that was got, or an empty one."""
    try:
        return _kept((installed.root() / FILE).stat().st_mtime_ns)
    except FileNotFoundError:
        return Listing()


def download(address: str, most: int) -> bytes:
    name = _("The marketplace")
    with reaching(name), getting(address, {"User-Agent": f"HoardStuff/{VERSION}"}, (10, 30)) as answer:
        if address == ADDRESS and answer.status_code == requests.codes.not_found:  # before its first release
            raise SourceError(_("The marketplace isn't open yet."))
        if answer.status_code != requests.codes.ok:
            raise SourceError(_("The marketplace answered with an error (%s).") % answer.status_code)
        return read(name, answer, most)


def get() -> Listing:
    """Asks for the list, and keeps it when it is newer. Raises SourceError with what to tell."""
    if not (signing.TEST_KEYS if TESTS else signing.KEYS):
        raise SourceError(_("The marketplace isn't open yet."))
    content = download(ADDRESS, MOST)
    try:
        found = _read(content)
    except signing.NotSigned as exc:
        log.warning("the list that came isn't from the marketplace")
        raise SourceError(_("The list that came isn't from the marketplace, so it isn't used.")) from exc
    except (ValueError, LookupError, TypeError, AttributeError) as exc:
        raise SourceError(_("This HoardStuff is too old for the marketplace. Update HoardStuff first.")) from exc
    now = latest()
    if found.number < now.number:
        raise SourceError(_("The list that came is older than the one that is here, so it isn't used."))
    installed.root().mkdir(parents=True, exist_ok=True)
    installed.write(installed.root() / FILE, content.decode())
    return found
