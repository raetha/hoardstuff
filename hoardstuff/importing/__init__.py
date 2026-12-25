"""Bringing in a list from another tracker.

`read` turns an uploaded file into `Record`s and touches neither the database nor the network, so what a
file holds can be shown before anything is saved. The trackers themselves are plugins."""

import logging

from django.utils.translation import gettext as _

from hoardstuff.lookup import doubt
from hoardstuff.plugins import BadFile, File, Result
from hoardstuff.plugins.loading import loaded

from .spreadsheet import NoTitle, read_spreadsheet

__all__ = ["NoTitle", "read"]

log = logging.getLogger(__name__)


def read(content: bytes, kind: str, columns: dict[str, str] | None = None) -> Result:
    """Everything in a file, which is recognised by what is in it and not by its name.

    *kind* is the `lookup` of the collection's type. It only matters for a spreadsheet from a tracker we
    don't know. *columns* says what its columns mean ({heading: target}), instead of guessing."""
    file = File(content)
    for plugin in loaded().plugins.values() if columns is None else ():
        if not plugin.reads_files:
            continue
        try:
            if plugin.recognises(file):
                return _doubted(plugin.read_file(file))
        except BadFile:
            raise
        except Exception as exc:
            log.exception("the plugin %s failed on a file", plugin.key)
            raise BadFile(_("The %(name)s plugin couldn't read this file.") % {"name": plugin.name}) from exc
    if file.is_zip:
        raise BadFile(_("None of this server's plugins can read this kind of file."))
    if file.root:
        raise BadFile(_("None of this server's plugins can read this kind of XML file."))
    return _doubted(read_spreadsheet(file.table, kind, columns))


def _doubted(found: Result) -> Result:
    """A file can hold anything, so each record is made to fit what it is for."""
    found.records = [record for record in map(doubt.record, found.records) if record.title]
    return found
