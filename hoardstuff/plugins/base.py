from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

from .files import File
from .record import Record, Result
from .signin import DeviceSignIn

API = 1  # raised when a plugin written for the one before would stop working


@dataclass
class Account:
    """Someone's account at a service."""

    secret: str = field(repr=False)  # an access token, or the key someone entered
    state: dict = field(default_factory=dict)  # for the plugin to remember things in, as JSON


class Plugin:
    """One outside service. Fill in what it can do: HoardStuff offers people only that.

    A plugin has no state of its own, and never touches the database."""

    api = API
    key = ""  # names it in the database, so it can never change
    name = ""
    about = ""  # one line for the person choosing it
    kinds: tuple[str, ...] = ()  # which collections it is for: books, screen, music, boardgames, videogames

    # ---- a file someone took out of the service

    file_help = ""  # where to find that file

    def recognises(self, file: File) -> bool:
        return False

    def read_file(self, file: File) -> Result:
        raise NotImplementedError

    # ---- an account to stay in step with

    # How people sign in: with a code at the service. Ask for a key only when the service has no such thing,
    # and never for the password they use there.
    signin: DeviceSignIn | None = None
    needs_app = False  # it signs in with a code, but HoardStuff isn't registered there yet, so nobody can
    key_help = ""  # what key to enter
    key_link = ""  # where to get it

    def check(self, account: Account) -> str:
        """The account's name over there. Raises SignInNeeded when the secret is wrong."""
        raise NotImplementedError

    def pull(self, account: Account) -> Iterable[Record]:
        """Everything on the person's lists. source_id has to stay the same from one time to the next."""
        raise NotImplementedError

    def push(self, account: Account, record: Record) -> str:
        """Makes the service agree with a record, and returns its source_id there.

        One without a source_id isn't there yet. An empty one is returned when the service doesn't know it."""
        raise NotImplementedError

    # What push sends: "progress" is how far someone is, with dates and rating. "owned" is only that they have
    # the thing, for a service that also tracks what people don't have. Then nobody can add all of its lists here.
    sends = "progress"
    knows_owned = True  # whether it can say that someone has a thing
    every_read = True  # whether it gives every time someone read or watched it, or only the last

    # ---- what it can do

    def _fills_in(self, *names: str) -> bool:
        return all(getattr(type(self), name) is not getattr(Plugin, name) for name in names)

    @property
    def reads_files(self) -> bool:
        return self._fills_in("recognises", "read_file")

    @property
    def pulls(self) -> bool:
        return self._fills_in("check", "pull")

    @property
    def pushes(self) -> bool:
        return self.pulls and self._fills_in("push")


def read_rows(source: str, file: File, record_of: Callable[[dict, int], Record]) -> Result:
    """A table with one thing in each row."""
    result = Result(source)
    for line, row in file.table.rows:
        record = record_of(row, line)
        if record.title:
            result.records.append(record)
        else:
            result.skipped.append(line)
    return result
