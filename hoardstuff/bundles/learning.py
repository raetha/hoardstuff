"""What the jobs of plugins found out, such as when a writer was born.

It is about no person here and belongs to nobody. But a list of it would tell what others have, so a plugin only gets to
see that in its jobs. On a page it asks about the names it has there."""

from datetime import timedelta

from django.utils import timezone

from hoardstuff import jobs, packages

from .kinds import Kind
from .models import Learned

AT_ONCE = 500  # names in one question to the database, which SQLite has a limit for


def key_of(name: str) -> str:
    """The same for every way of writing a name."""
    return packages.plain(name)[:200]


def _rows(kind: Kind, names) -> dict[str, Learned]:
    keys, found = list({key_of(name) for name in names} - {""}), {}
    here = Learned.objects.filter(plugin=kind.plugin, kind=kind.key, until__gt=timezone.now())
    for start in range(0, len(keys), AT_ONCE):
        found |= {row.key: row for row in here.filter(key__in=keys[start : start + AT_ONCE])}
    return found


def known(kind: Kind, names) -> dict[str, dict]:
    """What is known about these names, without those that nothing was found for."""
    names = [str(name) for name in names]
    rows = _rows(kind, names)
    return {name: row.data for name in names if (row := rows.get(key_of(name))) and row.data}


def due(kind: Kind, names) -> list[str]:
    """Those to ask about: the ones that nobody asked about yet, and then those for which half the time is over, the
    oldest first. So what is still needed never goes before there is something newer."""
    names = list({key_of(name): name for name in reversed([str(name) for name in names]) if key_of(name)}.values())
    rows, now = _rows(kind, names), timezone.now()
    new = [name for name in reversed(names) if key_of(name) not in rows]
    old = [row for row in rows.values() if now - row.learned_at > (row.until - row.learned_at) / 2]
    called = {key_of(name): name for name in names}
    return new + [called[row.key] for row in sorted(old, key=lambda row: row.learned_at)]


def learn(kind: Kind, name: str, data: dict, days: int) -> None:
    """Notes what was found about a name. Nothing is noted too, so that it isn't asked each time."""
    if not (key := key_of(name)):
        return
    now = timezone.now()
    found = {"data": kind.clean(data) or {}, "learned_at": now, "until": now + timedelta(days=days)}
    Learned.objects.update_or_create(plugin=kind.plugin, kind=kind.key, key=key, defaults=found)


@jobs.every(minutes=6 * 60)
def forget_what_was_learned() -> None:
    """Also what a plugin learned that isn't here any more."""
    Learned.objects.filter(until__lte=timezone.now()).delete()
