"""What several people do at the same moment. Each of these keeps one from undoing what another just did, and
docs/architecture.md, "Several people at once", says when to use which.

    Model               saves only the columns that were changed since the thing was read
    take_over()         brings something up to date that was read before its row was locked
    held()              holds rows until the transaction is over
    Clash               what someone is told when neither can be had: nothing is saved, and they can try again
    ClashMiddleware     shows that, also for what only the database noticed"""

import logging

from django.core.exceptions import ObjectDoesNotExist, ObjectNotUpdated
from django.db import DEFAULT_DB_ALIAS, IntegrityError, OperationalError, connections, models
from django.shortcuts import render

log = logging.getLogger(__name__)

# What each database says when two wait for each other, or one waited too long: PostgreSQL, MariaDB and SQLite.
STUCK_STATES = {"40001", "40P01", "55P03"}
STUCK_NUMBERS = {1020, 1205, 1213}


class Clash(Exception):  # noqa: N818 - nobody did anything wrong
    """Someone else changed the same thing, so that this can't be done any more as it was meant."""


class Model(models.Model):
    """A model whose save() writes only what was changed since it was read. Otherwise the last one to save something
    writes back all that others changed about it meanwhile. One that was deleted meanwhile raises NotUpdated and isn't
    made again."""

    _was = None  # what each column was when it was read or saved, by name

    class Meta:
        abstract = True

    @classmethod
    def _in_json(cls) -> list[str]:
        """The columns whose value can be changed in place. What they were is kept as text."""
        if "_json" not in cls.__dict__:
            cls._json = [field.attname for field in cls._meta.concrete_fields if isinstance(field, models.JSONField)]
        return cls._json

    @classmethod
    def from_db(cls, db, field_names, values, **more):
        found = super().from_db(db, field_names, values, **more)
        was = found.__dict__.copy()  # quick, since pages read thousands of things
        for name in cls._in_json():
            if name in was:
                was[name] = repr(was[name])
        found._was = was
        return found

    def refresh_from_db(self, using=None, fields=None, from_queryset=None):
        fields = fields and list(fields)  # Django takes some out
        super().refresh_from_db(using=using, fields=fields, from_queryset=from_queryset)
        self._note(fields)

    def _columns(self) -> dict:
        """What the columns that were read are now, to compare with later."""
        names = [field.attname for field in self._meta.concrete_fields if field.attname in self.__dict__]
        return {name: repr(self.__dict__[name]) if name in self._in_json() else self.__dict__[name] for name in names}

    def _note(self, fields=None) -> None:
        now = self._columns()
        if fields:
            names = {self._meta.get_field(name).attname for name in fields}
            now = (self._was or {}) | {name: value for name, value in now.items() if name in names}
        self._was = now

    @property
    def altered(self) -> set[str]:
        """The columns that aren't as they were when it was read."""
        was = self._was or {}
        return {name for name, value in self._columns().items() if name not in was or was[name] != value}

    def write(self, **columns) -> None:
        """Writes only these, without the rest of what save() does. After an update() through a query, save() wouldn't
        know what is in the row now."""
        type(self)._base_manager.filter(pk=self.pk).update(**columns)
        for name, value in columns.items():
            setattr(self, name, value)
        self._note(columns)

    def save(self, *, force_insert=False, force_update=False, using=None, update_fields=None):
        there = self._state.db or DEFAULT_DB_ALIAS
        known = self._was is not None and not self._state.adding and (using or there) == there
        if known and update_fields is None and not force_insert:
            altered = self.altered
            if self._meta.pk.attname not in altered:
                columns = self._meta.concrete_fields
                update_fields = [
                    one.name for one in columns if one.attname in altered or getattr(one, "auto_now", False)
                ]
        super().save(force_insert=force_insert, force_update=force_update, using=using, update_fields=update_fields)
        if update_fields is None or update_fields:
            self._note(update_fields)


def take_over(thing: Model, now: Model) -> None:
    """Gives something that was read earlier what its row says now, except what was changed about it here."""
    altered = thing.altered
    for field in thing._meta.concrete_fields:
        if field.attname not in altered and field.attname in now.__dict__:
            setattr(thing, field.attname, now.__dict__[field.attname])
    thing._was = now._was


def held(rows: models.QuerySet, *, leaving: bool = False) -> models.QuerySet:
    """The same rows, which nobody else can change until the transaction is over. PostgreSQL still lets others add
    what belongs to them, such as a loan of a thing, unless they are *leaving*: about to be deleted. SQLite lets one
    transaction at a time write anyway."""
    can_add = connections[rows.db].features.has_select_for_no_key_update and not leaving
    return rows.select_for_update(no_key=can_add)


# ---- telling


def _is_stuck(error: OperationalError) -> bool:
    cause = error.__cause__
    if getattr(cause, "sqlstate", None) in STUCK_STATES or "database is locked" in str(error):
        return True
    return bool(error.args) and error.args[0] in STUCK_NUMBERS


def is_clash(request, error: Exception) -> bool:
    """Whether something went wrong because another was quicker, as far as that can be told."""
    if isinstance(error, (IntegrityError, ObjectDoesNotExist)):
        return request.method not in ("GET", "HEAD")
    return isinstance(error, (Clash, ObjectNotUpdated)) or (isinstance(error, OperationalError) and _is_stuck(error))


class ClashMiddleware:
    """Tells someone in plain words that another was quicker. What a transaction did is undone by then."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_exception(self, request, error):
        if not is_clash(request, error):
            return None
        if not isinstance(error, (Clash, ObjectNotUpdated)):
            # Two that did the same at once, most likely. If it wasn't that, this is how to find out.
            log.warning("a change was refused by the database", exc_info=error)
        return render(request, "clash.html", status=409)
