"""What waits, what it waits for, and asking the administrators for that."""

from datetime import timedelta
from itertools import groupby
from urllib.parse import urlencode

from django.urls import reverse
from django.utils import timezone

from hoardstuff import jobs
from hoardstuff.inventory.models import CollectionType
from hoardstuff.notices import telling

from .models import Scan

MOST = 100  # that one person can keep. The oldest make way
LOOSE = timedelta(days=1)  # how long a photo is there that nobody did anything with


def of(person) -> list[Scan]:
    """What they kept for later. Each says whether its type has come (`ready`)."""
    found = list(person.scans.filter(kept=True))
    here = _offered({one.wants for one in found})
    for one in found:
        one.ready = one.wants in here
    return found


def _offered(keys: set[str]) -> set[str]:
    keys = keys - {""}
    if not keys:
        return set()
    found = CollectionType.objects.filter(slug__in=keys, builtin=True, offered=True)
    return set(found.values_list("slug", flat=True))


def keep(person, *, code: str = "", scan: Scan | None = None, name: str = "", wants: str = "") -> Scan:
    """Keeps it for later. The same code is only kept once."""
    scan = scan or (person.scans.filter(code=code).first() if code else None) or Scan(person=person, code=code)
    scan.kept, scan.name = True, (name or scan.name)[:300]
    scan.wants = wants or scan.wants
    scan.save()
    for old in person.scans.filter(kept=True)[MOST:]:
        old.delete()
    return scan


def ask(scan: Scan, entry) -> None:
    """Asks whoever runs the server for a type. They see it on their first page, and get an email if they want those."""
    first = not scan.person.scans.filter(wants=entry.key, asked=True).exists()
    scan.write(asked=True, wants=entry.key)
    if first:
        telling.wanted(entry, scan.person)


def asked_for() -> list[dict]:
    """The types that people asked for and that aren't there yet, with who asked. For administrators."""
    rows = list(Scan.objects.filter(asked=True).exclude(wants="").select_related("person").order_by("wants", "pk"))
    there = _offered({row.wants for row in rows})
    found = []
    for key, those in groupby((row for row in rows if row.wants not in there), key=lambda row: row.wants):
        found.append({"key": key, "people": list(dict.fromkeys(str(row.person) for row in those))})
    return found


def found_its_place(person, item) -> None:
    """What was added needs to wait no longer."""
    if item.identifier:
        person.scans.filter(code=item.identifier).delete()


def back_to(asked) -> str:
    """The scanner with what someone was adding, for a page that first makes or adds something for it. Nothing when
    they came from elsewhere."""
    found = {name: asked[name][:300] for name in ("scan", "q") if asked.get(name)}
    return f"{reverse('scan_add')}?{urlencode(found)}" if found else ""


def refuse(key: str) -> None:
    """Not that type, or not now. What people kept stays with them."""
    Scan.objects.filter(wants=key, asked=True).update(asked=False)


@jobs.every(minutes=60)
def clear_photos() -> None:
    """Takes away the photos that nobody did anything with."""
    for scan in Scan.objects.filter(kept=False, added_at__lt=timezone.now() - LOOSE):
        scan.delete()
