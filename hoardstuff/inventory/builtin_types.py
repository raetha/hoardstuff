"""The collection types every server starts with, from the packages that come with HoardStuff. Copied into the database
after each migration."""

import logging

from django.db import DatabaseError

from hoardstuff.packages import COLLECTIONS, installed

log = logging.getLogger(__name__)

BUILTIN_TYPES = [package.row for package in COLLECTIONS]


def _stored(alias: str) -> dict:
    from .models import CollectionType

    slugs = [spec["slug"] for spec in BUILTIN_TYPES]
    return {kind.slug: kind for kind in CollectionType.objects.using(alias).filter(slug__in=slugs)}


def _differs(spec: dict, kind) -> bool:
    return kind is None or not kind.builtin or any(getattr(kind, name) != value for name, value in spec.items())


def outdated(alias: str) -> bool:
    """Whether the types in the database aren't those of the packages."""
    stored = _stored(alias)
    return any(_differs(spec, stored.get(spec["slug"])) for spec in BUILTIN_TYPES)


def save(alias: str) -> None:
    """Copies the types of the packages into the database. One that is new there is off, such as after an update, unless
    someone just got it from the marketplace."""
    from .models import CollectionType

    chosen = installed.choices()
    kinds = CollectionType.objects.using(alias)
    stored = _stored(alias)
    for spec in BUILTIN_TYPES:
        kind = stored.get(spec["slug"])
        if kind and not kind.builtin:  # someone made their own before there was one: theirs stays as it is
            number = 2
            while kinds.filter(slug=f"{spec['slug']}-{number}").exists():
                number += 1
            kind.slug = f"{spec['slug']}-{number}"
            kind.save(update_fields=["slug"])
            kind = None
        if _differs(spec, kind):
            row = {**spec, "builtin": True, "created_by": None}
            first = row | {"offered": installed.is_on({"package": spec["slug"]}, chosen)}
            kinds.update_or_create(slug=spec["slug"], defaults=row, create_defaults=first)


def catch_up() -> None:
    """The same when a worker starts. Another may be doing it at the same moment."""
    try:
        if outdated("default"):
            save("default")
    except DatabaseError as exc:
        log.warning("the types were not compared with their packages: %s", exc)
