"""The files that plugins need and that are too large to come with them, such as the list of what all cards look like.

A plugin says in its plugin.json where one is and how large it can be. HoardStuff gets it, so a plugin never reaches
another machine itself, once someone here has a collection that the plugin is for. It is unpacked and in the data
folder, and never in a backup, since anyone can download it."""

import hashlib
import logging
import os
import tempfile
import threading
import zlib
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlsplit

from django.conf import settings
from django.core.cache import cache
from django.utils import timezone

from hoardstuff import jobs, needs, packages
from hoardstuff.inventory.models import Collection
from hoardstuff.lookup.http import SourceError, body_of, getting, reaching, user_agent

from . import running
from .recognizing import Recognizer

log = logging.getLogger(__name__)
FOLDER = "fetched"
MB = 1000 * 1000
WAIT = 10 * 60  # seconds before a page asks for one again

_loaded: dict[Path, tuple[int, object]] = {}
_loading = threading.Lock()


@dataclass(frozen=True)
class File:
    installed: running.Installed
    name: str
    spec: dict  # what plugin.json says of it

    @property
    def path(self) -> Path:
        """One from another address is another file, so that a new form of it never gets into a plugin that doesn't know
        that yet, or the other way round."""
        mark = hashlib.sha256(self.spec["address"].encode()).hexdigest()[:8]
        return settings.DATA_DIR / FOLDER / f"{self.installed.key}-{self.name}-{mark}"

    @property
    def is_here(self) -> bool:
        return self.path.exists()

    @property
    def is_due(self) -> bool:
        try:
            made = self.path.stat().st_mtime
        except FileNotFoundError:
            return True
        return timezone.now().timestamp() - made > timedelta(days=self.spec["days"]).total_seconds()

    def takes(self, download: int) -> needs.Needs:
        return needs.fetched(download, self.spec["kept"], self.spec["memory"])

    @property
    def needed(self) -> needs.Needs:
        """What it takes to have it, by how large it is now."""
        return self.takes(needs.size_of(self.spec["address"]) or self.spec["usual"] * MB)

    def load(self):
        """What the plugin made of it, or None when it isn't here yet or can't be read. It is only read once someone
        needs it, and then stays in memory."""
        with _loading:
            try:
                made = self.path.stat().st_mtime_ns
                if self.path not in _loaded or _loaded[self.path][0] != made:
                    _loaded[self.path] = made, self.installed.feature.read(self.name, self.path.read_bytes())
            except FileNotFoundError:
                _loaded.pop(self.path, None)
            except Exception as exc:
                log.warning("what %s fetched can't be read: %s", self.installed.key, type(exc).__name__)
                _loaded.pop(self.path, None)
            return _loaded[self.path][1] if self.path in _loaded else None

    def fetch(self) -> None:
        """Gets it anew. Raises SourceError when that doesn't work, and leaves the old one."""
        site = urlsplit(self.spec["address"]).hostname
        with reaching(site), getting(self.spec["address"], {"User-Agent": user_agent()}, (5, 30)) as answer:
            if answer.status_code != 200:
                raise SourceError(f"{site} answered {answer.status_code}", answer.status_code)
            packed = body_of(answer, self.spec["most"] * MB, within=600)
        if not self.takes(len(packed)).fits():
            raise SourceError("there isn't enough room on the disk for it")
        body = self._unpacked(packed, site)
        self.path.parent.mkdir(exist_ok=True)
        # Whole or not at all, since another process may be reading it.
        with tempfile.NamedTemporaryFile(dir=self.path.parent, prefix=".part-", delete=False) as part:
            part.write(body)
        try:
            os.replace(part.name, self.path)
        except OSError:
            os.unlink(part.name)
            raise
        for other in self.path.parent.glob(f"{self.installed.key}-{self.name}-*"):
            if other != self.path:  # from another address, which this plugin had before
                other.unlink(missing_ok=True)

    def _unpacked(self, packed: bytes, site: str) -> bytes:
        try:
            opener = zlib.decompressobj(wbits=31)
            body = opener.decompress(packed, self.spec["unpacked"] * MB)
            if not opener.eof:
                raise ValueError("cut off or too long")
            self.installed.feature.read(self.name, body)
        except Exception as exc:  # whatever the plugin makes of it
            raise SourceError(f"{site} sent something that can't be read") from exc
        return body

    def ask_soon(self) -> None:
        """Gets it for a page that needs it now, and doesn't wait for that."""
        if cache.add(f"fetched-{self.path.name}", 1, WAIT):
            jobs.soon(lambda: _try(self))


def files_of(installed: running.Installed) -> list[File]:
    return [File(installed, name, spec) for name, spec in installed.spec.get("fetches", {}).items()]


def known(camera: running.Installed | None) -> Recognizer | None:
    """What a plugin of the camera knows, or None as long as its file isn't here."""
    return next((file.load() for file in files_of(camera)), None) if camera else None


def _try(file: File) -> None:
    try:
        file.fetch()
    except (SourceError, OSError) as exc:
        log.warning("%s was not fetched for %s: %s", file.name, file.installed.key, exc)


@jobs.every(minutes=60)
def fetch_what_is_due() -> None:
    """A server where nobody has a collection that a plugin is for never asks for its files."""
    (settings.DATA_DIR / "card-pictures").unlink(missing_ok=True)  # until the first release: it is in FOLDER now
    for installed in running.loaded().values():
        due = [file for file in files_of(installed) if file.is_due]
        if due and Collection.objects.filter(type__lookup__in=packages.with_plugin(installed.key)).exists():
            for file in due:
                _try(file)
