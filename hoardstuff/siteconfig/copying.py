"""Copies everything from one database to another, through the models, so any two kinds will do.

It changes which databases this process knows, so the process that serves pages only
does it while a new server is being set up (hoardstuff/setup), and otherwise leaves it to commands."""

from collections.abc import Callable
from contextlib import contextmanager
from itertools import batched

from django.apps import apps
from django.core.management.color import no_style
from django.db import DatabaseError, connections, transaction

AT_A_TIME = 500


class Failed(Exception):
    """Why nothing was copied. The message is shown to the person."""


@contextmanager
def known_as(alias: str, config: dict):
    """Lets Django use another database under this name for a while."""
    connections.settings[alias] = connections.configure_settings({"default": {}, alias: config})[alias]
    try:
        yield connections[alias]
    finally:
        connections[alias].close()
        del connections[alias], connections.settings[alias]


def all_models() -> list:
    return [model for model in apps.get_models(include_auto_created=True) if model._meta.managed]


def _write(model, rows, alias: str) -> None:
    """Like bulk_create, but as they are: that would put today in every "added at" and "changed at"."""
    fields = model._meta.local_concrete_fields
    most = max(connections[alias].ops.bulk_batch_size(fields, rows), 1)
    with transaction.atomic(using=alias):
        for some in batched(rows, most, strict=False):
            model._base_manager.using(alias)._insert(some, fields=fields, using=alias, raw=True)


def _insert(model, rows, alias: str) -> None:
    try:
        _write(model, rows, alias)
    except DatabaseError:
        for row in rows:  # one by one, to say which it is
            try:
                _write(model, [row], alias)
            except DatabaseError as error:
                raise Failed(
                    f"The new database doesn't take {model._meta.verbose_name} {row.pk}: {error}\nNothing was copied."
                ) from error


def everything(old: str, new: str, tell: Callable[[str], None] = lambda line: None) -> None:
    """Replaces all that is in the new database. In one go, so that it either all arrives or nothing does."""
    models = all_models()
    there = connections[new]
    with there.constraint_checks_disabled(), transaction.atomic(using=old), transaction.atomic(using=new):
        for model in models:
            # Only this table's rows. Django would first empty what points to them, which some rules forbid.
            model._base_manager.using(new).all()._raw_delete(new)
        for model in models:
            rows = model._base_manager.using(old).order_by("pk")
            for some in batched(rows.iterator(AT_A_TIME), AT_A_TIME, strict=False):
                _insert(model, some, new)
            count, arrived = rows.count(), model._base_manager.using(new).count()
            if count != arrived:
                raise Failed(
                    f"Only {arrived} of {count} {model._meta.verbose_name_plural} arrived. Nothing was copied."
                )
            if arrived and model.__module__.startswith("hoardstuff."):
                tell(f"{arrived:>9,} {model._meta.verbose_name_plural}")
        there.check_constraints()
    for sql in there.ops.sequence_reset_sql(no_style(), models):
        with there.cursor() as cursor:
            cursor.execute(sql)
