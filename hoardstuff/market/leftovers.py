"""What a package has on this server that is only there because of it, and deleting that.

Turning something off keeps it all. Whoever does so is asked, and can also come back for it later, so nothing that
somebody only tried stays for good. What a service filled in belongs to the things by now and is never touched, and a
type has nothing here: its collections are people's own, and stay open to them while it is off.

It is said in numbers only, never what or whose."""

import ast
import logging
from functools import partial

from django.conf import settings
from django.db import transaction
from django.utils.translation import gettext as _
from django.utils.translation import ngettext

from hoardstuff import connections, siteconfig
from hoardstuff.accounts.models import User
from hoardstuff.bundles.models import Bundle, Learned
from hoardstuff.connections.models import Connection
from hoardstuff.inventory.models import MarketPrice
from hoardstuff.jobs.models import Job
from hoardstuff.plugins import running
from hoardstuff.plugins.fetched import FOLDER
from hoardstuff.plugins.parts import MARK
from hoardstuff.seeing.fetching import folder as models_folder
from hoardstuff.seeing.models import Keywords, Look
from hoardstuff.tracking.models import OutsideId

log = logging.getLogger(__name__)


def keys_of(package) -> list[str]:
    """What the code of a service calls itself where it stores something, which can be several. Read without running
    it, since it may be off."""
    tree = ast.parse((package.folder / "__init__.py").read_text(encoding="utf-8"))
    found = []
    for one in tree.body:
        for line in one.body if isinstance(one, ast.ClassDef) else ():
            if not isinstance(line, ast.Assign):
                continue
            into, given = line.targets[0], line.value
            pairs = [(into, given)]  # key = "tmdb", or key, name = "tmdb", "TMDB"
            if isinstance(into, ast.Tuple) and isinstance(given, ast.Tuple):
                pairs = zip(into.elts, given.elts, strict=False)
            found += [value.value for name, value in pairs if getattr(name, "id", "") == "key" and _is_text(value)]
    return found


def _is_text(value) -> bool:
    return isinstance(value, ast.Constant) and isinstance(value.value, str)


def _said(*rows: tuple[int, str]) -> list[str]:
    return [text % {"total": total} for total, text in rows if total]


# ---- services


def _keys_here(keys: list[str]) -> list[str]:
    """The settings with the server's own key for it, that someone filled in here."""
    saved = siteconfig.saved()
    names = [name for key in keys for name in connections.SETTINGS.get(key, ()) if name]
    return [name for name in names if saved.get(name) and not siteconfig.OPTIONS[name].pinned]


def _of_service(package) -> list[str]:
    return _of_keys(keys_of(package))


def _of_keys(keys: list[str]) -> list[str]:
    linked = Connection.objects.filter(service__in=keys).count()
    prices = MarketPrice.objects.filter(source__in=keys).count()
    numbers = OutsideId.objects.filter(service__in=keys).count()
    found = _said(
        (linked, ngettext("%(total)s linked account or key.", "%(total)s linked accounts or keys.", linked)),
        (prices, ngettext("%(total)s price that it said.", "%(total)s prices that it said.", prices)),
        (numbers, ngettext("%(total)s thing matched with it.", "%(total)s things matched with it.", numbers)),
    )
    return [*found, _("This server's key for it.")] if _keys_here(keys) else found


def _clear_keys(keys: list[str]) -> None:
    Connection.objects.filter(service__in=keys).delete()  # with what syncs through it
    OutsideId.objects.filter(service__in=keys).delete()
    MarketPrice.objects.filter(source__in=keys).delete()
    for name in _keys_here(keys):
        siteconfig.save(name, "")


# ---- features, which can be gone from this server while what people made is still there


def _files(key: str, sees: bool) -> list:
    """What it downloaded, which a server can get again."""
    found = [*(settings.DATA_DIR / FOLDER).glob(f"{key}-*")]
    return [*found, *(one for one in models_folder().glob("*") if one.is_file())] if sees else found


def _sees(package) -> bool:
    return bool(package and "sees" in package.spec)


def _of_feature(key: str, package=None) -> list[str]:
    learned = Learned.objects.filter(plugin=key).exclude(data={}).count()
    words = Keywords.objects.exclude(words="").count() if _sees(package) else 0
    found = [
        *running.kept(key),
        *_said(
            (words, ngettext("Keywords of %(total)s thing.", "Keywords of %(total)s things.", words)),
            (learned, ngettext("%(total)s name that it looked up.", "%(total)s names that it looked up.", learned)),
        ),
    ]
    return [*found, _("Files that it downloaded.")] if _files(key, _sees(package)) else found


def _clear_feature(key: str, package=None) -> None:
    Bundle.objects.filter(plugin=key).delete()
    Learned.objects.filter(plugin=key).delete()
    Job.objects.filter(name__startswith=f"{key}:").delete()
    _leave_home(f"{MARK}{key}")
    if _sees(package):
        Look.objects.all().delete()
        Keywords.objects.all().delete()
    for file in _files(key, _sees(package)):
        transaction.on_commit(partial(file.unlink, missing_ok=True))


def _leave_home(part: str) -> None:
    """Takes a part out of how people arranged their home page."""
    for person in User.objects.exclude(home={}).only("pk", "home"):
        kept = {name: [one for one in some if one != part] for name, some in person.home.items()}
        if kept != person.home:
            person.write(home=kept)


# ---- any of them


def of(entry, person) -> list[str]:
    """What there is, in words, for this administrator."""
    if entry.extra:
        return entry.extra.kept(person)
    if entry.section == "features":
        return _of_feature(entry.key, entry.here)
    return _of_service(entry.here) if entry.section == "services" and entry.here else []


@transaction.atomic
def clear(entry) -> None:
    """Deletes it, for everyone and for good."""
    if entry.extra:
        entry.extra.clear()
        _leave_home(entry.key)
    elif entry.section == "features":
        _clear_feature(entry.key, entry.here)
    elif entry.section == "services" and entry.here:
        _clear_keys(keys_of(entry.here))
    log.warning("all that was there of %s was deleted", entry.key)


def of_nobody(entries) -> dict[str, list[str]]:
    """What is left of plugins and services that were removed from this server, by the name each has in its code."""
    known = {one.key for one in entries if one.section == "features"}
    made = {key for rows in (Bundle, Learned) for key in rows.objects.values_list("plugin", flat=True).distinct()}
    found = {key: _of_feature(key) for key in made - known}
    for key in _gone_services(entries):
        found[key] = [*found.get(key, []), *_of_keys([key])]
    return {key: found[key] for key in sorted(found) if found[key]}


def _gone_services(entries) -> set[str]:
    here = {key for one in entries if one.section == "services" and one.here for key in keys_of(one.here)}
    linked = Connection.objects.values_list("service", flat=True).distinct()
    return {*linked, *MarketPrice.objects.exclude(source="").values_list("source", flat=True).distinct()} - here


@transaction.atomic
def clear_of_nobody(key: str, entries) -> None:
    if key not in {one.key for one in entries if one.section == "features"}:
        _clear_feature(key)
    if key in _gone_services(entries):
        _clear_keys([key])
    log.warning("all that was left of %s was deleted", key)
