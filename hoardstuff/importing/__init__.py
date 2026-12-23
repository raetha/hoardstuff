"""Reading the lists other trackers let people take out.

`read` turns an uploaded file into `Record`s and touches neither the database nor the network, so what a
file holds can be shown before anything is saved. To add a tracker: a reader in `trackers.py`, and its
place in `READERS`."""

from .files import BadFile, open_table
from .record import Read, Record, Result, Status
from .spreadsheet import read_spreadsheet
from .trackers import READERS, read_dvd_profiler

__all__ = ["BadFile", "Read", "Record", "Result", "Status", "read"]


def read(content: bytes, kind: str, columns: dict[str, str] | None = None) -> Result:
    """Everything in a file, which is recognised by what is in it and not by its name.

    *kind* is the `lookup` of the collection's type. It only matters for a spreadsheet from a tracker we
    don't know. *columns* says what its columns mean ({heading: target}), instead of guessing."""
    if content.lstrip(b"\xef\xbb\xbf \t\r\n").startswith(b"<") or content[:4] in (b"\xff\xfe<\0", b"\xfe\xff\0<"):
        return read_dvd_profiler(content)
    table = open_table(content)
    if columns is None:
        for reader in READERS:
            if reader.needs <= set(table.headings):
                return reader.read(table)
    return read_spreadsheet(table, kind, columns)
