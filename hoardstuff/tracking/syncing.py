"""Keeps linked accounts in step with what people have here.

Only one person's side of a thing goes back and forth: how far they are, dates and ratings. What changed since
the last time counts, on either side, and when both changed the same, what was said here stands."""

import logging
import time
from datetime import date, timedelta
from decimal import Decimal
from itertools import islice

from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import ngettext

from hoardstuff import jobs
from hoardstuff.connections.models import Connection
from hoardstuff.importing.models import Unfilled
from hoardstuff.importing.saving import REMOVED, Known, bring_in, ids_of, show_of
from hoardstuff.inventory import private, seasons
from hoardstuff.inventory.models import ADDS, Collection
from hoardstuff.lookup import doubt, limits
from hoardstuff.plugins import Account, Busy, Full, Plugin, Read, Record, ServiceError, SignInNeeded, Status
from hoardstuff.plugins.loading import loaded
from hoardstuff.plugins.signin import Tokens, renew
from hoardstuff.plugins.web import at_most
from hoardstuff.together import held

from . import series
from .models import Link, OutsideId, Personal, Synced

log = logging.getLogger(__name__)
EVERY = timedelta(hours=1)
SOON = timedelta(minutes=1)
LONGEST = 40  # seconds for each turn
# For getting the whole list of one account: seconds, bytes and things. Discogs gives 100 things a second.
LIST_WITHIN, LIST_BYTES, LIST_THINGS = 20 * 60, 300 * 1024 * 1024, 100_000
ASK_AGAIN = timedelta(days=30)  # about a thing the service didn't know
SENT = "sent"  # the number of what was only put in a collection there, until a pull tells the real one
FIELDS = ("status", "rating", "reads", "pages_read", "seconds_heard")


class OutOfTime(Exception):
    pass


# ---- the account


def learn_folders(held: Connection, plugin: Plugin, account: Account) -> None:
    """Remembers which folders there are, for people to pick from. The caller saves it."""
    if plugin.can("folders"):
        held.state["folders"] = doubt.folders(plugin.folders(account))


def account_of(link: Link, plugin: Plugin) -> Account:
    """The account, with a token that works."""
    held = link.connection
    state = held.state
    if plugin.signin and state.get("refresh"):
        tokens = Tokens(held.secret, state["refresh"], state.get("expires_at", 0))
        if tokens.old:
            with limits.on_behalf_of(plugin):
                tokens = renew(plugin.name, plugin.signin, tokens)
            keep_tokens(held, tokens)
    return Account(held.secret, state.setdefault("plugin", {}))


def keep_tokens(connection, tokens: Tokens) -> None:
    """Saves them straight away: the ones before may not work a second time."""
    connection.secret = tokens.access
    connection.state = {**connection.state, "refresh": tokens.refresh, "expires_at": tokens.expires_at}
    # Not save(), which would bring back an account that was unlinked in the meantime.
    Connection.objects.filter(pk=connection.pk).update(secret=connection.secret, state=connection.state)


# ---- both sides, in the same words


def there(record: Record) -> dict:
    known = Personal()
    known.take(record)
    return _said(known)


def _said(mine: Personal) -> dict:
    return {
        "status": mine.status, "rating": str(Decimal(mine.rating).normalize()) if mine.rating else "",
        "reads": mine.reads, "pages_read": mine.pages_read, "seconds_heard": mine.seconds_heard,
    }  # fmt: skip


def _same(name: str, one, other, whole_stars: bool = False) -> bool:
    if name == "rating" and one and other:
        # Services round to half or whole stars, which isn't someone changing their mind.
        return abs(Decimal(one) - Decimal(other)) <= Decimal("0.5" if whole_stars else "0.25")
    if name == "reads":
        return [read.get("finished") for read in one or []] == [read.get("finished") for read in other or []]
    return (one or None) == (other or None)


def every_date(one: list[dict], other: list[dict]) -> list[dict]:
    """The reads of both, each once."""
    kept = {read.get("finished"): read for read in (*other, *one)}
    return sorted(kept.values(), key=lambda read: read.get("finished") or "9999")


def settle(before: dict, here: dict, theirs: dict, whole_stars: bool = False) -> dict:
    """What both should say. *before* has what each said the last time, or nothing the first time: then the service
    counts, since that is where someone kept it until now, and what it doesn't have is filled in from here."""
    if "here" not in before:
        return {name: theirs[name] or here[name] for name in FIELDS}
    return {
        name: theirs[name]
        if _same(name, here[name], before["here"][name])
        and not _same(name, theirs[name], before["there"][name], whole_stars)
        else here[name]
        for name in FIELDS
    }


def _record_of(item, said: dict, remote_id: str, user, folder: str = "") -> Record:
    def day(value):
        return date.fromisoformat(value) if value else None

    # The plugin may be someone else's code, so it only gets what this person may know.
    knows, data = private.knows(item, user), item.data
    if not knows:
        told = {field["key"] for field in item.collection.type.fields if not field.get("private")}
        data = {key: value for key, value in item.data.items() if key in told}
    number = show_of(item)
    return Record(
        title=item.title, maker=item.maker, year=item.year, identifier=item.identifier, amazon=item.amazon,
        series=item.series, series_number=item.series_number, data=data, copies=item.copies,
        owned=item.belongs_to in (user, None),
        status=Status(said["status"]) if said["status"] else None,
        rating=Decimal(said["rating"]) if said["rating"] else None,
        reads=[Read(day(read.get("started")), day(read.get("finished"))) for read in said["reads"]],
        pages_read=said["pages_read"], seconds_heard=said["seconds_heard"], source_id=remote_id, folder=folder,
        ids={"tmdb": number} if number else ids_of(item), show=bool(number or seasons.read(item.data)),
        acquired_on=item.acquired_on if knows else None,
    )  # fmt: skip


# ---- one turn


def _number(record: Record) -> str:
    """What a record goes by in Link.added. Someone can have the same thing in two folders."""
    return f"{record.source_id}@{record.folder}" if record.source_id and record.folder else record.source_id


class Turn:
    def __init__(self, link: Link, plugin: Plugin, until: float):
        self.link, self.plugin, self.until = link, plugin, until
        self.user = link.connection.user
        self.full, self.left = set(), 0  # the limits that were reached, and how many things didn't fit
        self.owns = plugin.sends == "owned"  # it is only told what this person has
        self.keeps = plugin.sends in ("owned", "both")  # it has a list of what this person has
        self.one_way = self.owns or not plugin.pushes  # what someone says here never goes there
        self.synced = {synced.collection_id: synced for synced in link.active}
        shelves = Collection.objects.visible_to(self.user).with_people().filter(type__lookup__in=plugin.kinds)
        shelves = [shelf for shelf in shelves if shelf.role_of(self.user) in ADDS]
        self.shelves = [shelf for shelf in shelves if shelf.pk in self.synced]
        # Some people keep a collection for each service, and those may overlap.
        apart = Synced.objects.filter(link__connection__user=self.user, done_at=None).values_list(
            "collection_id", flat=True
        )
        self.others = [shelf for shelf in shelves if shelf.pk not in {*self.synced, *apart}]
        adding = (self.synced[shelf.pk] for shelf in self.shelves)
        self.adding = {synced.folder: synced for synced in adding if synced.add != Synced.Add.NONE}

    def run(self) -> None:
        self.account = account_of(self.link, self.plugin)
        learn_folders(self.link.connection, self.plugin, self.account)
        records, trouble = [], None
        try:
            with at_most(LIST_WITHIN, LIST_BYTES):
                records.extend(map(doubt.record, islice(self.plugin.pull(self.account), LIST_THINGS)))
        except Exception as exc:
            if not records:
                raise
            trouble = exc  # films still count when the list of series can't be read
        # A long list takes most of a turn, and something should still be sent then.
        self.until = max(self.until, time.monotonic() + LONGEST / 4)
        self._learn_name()
        known, new, met = Known(*self.shelves, whose=self.user), [], set()
        # What someone has in a collection that syncs with nothing isn't added a second time.
        others = Known(*self.others, whose=self.user)
        # Nor is what they removed or sold here, which the service may still have as theirs.
        removed = Known(*self.shelves, whose=self.user, among=REMOVED)
        stays_away = []
        ids = OutsideId.objects.filter(user=self.user, service=self.plugin.key)
        self.ids = {found.item_id: found for found in ids}
        # Someone can have the same thing in two folders. What is in the collection for a folder answers for that one,
        # before anything else is taken for it.
        at_home = {synced.folder: pk for pk, synced in self.synced.items() if synced.folder}
        sure = {
            number: known.take(self.plugin.key, record, within=at_home[record.folder])
            for number, record in enumerate(records) if record.folder in at_home and not record.show
        }  # fmt: skip
        for number, record in enumerate(records):
            if record.show:
                continue
            item = sure.get(number) or known.take(self.plugin.key, record)
            if not item and self._wanted(record) and not others.take(self.plugin.key, record):
                if not removed.take(self.plugin.key, record):
                    new.append(record)
                    continue
                stays_away.append(_number(record))
            # Without a copy of their own, how far they are goes on someone else's.
            item = item or known.take(self.plugin.key, record, anyones=True)
            for one in (item, *known.twins(record)) if item else ():
                met.add(one.pk)
                self._agree(one, record)
        shows = [record for record in records if record.show]
        new += self._series(shows, known, others, removed, met)
        self._add(new)
        self._remember(stays_away)  # also once the bin is emptied
        if trouble:
            raise trouble  # before sending: what looks new may be on the part that is missing
        if self.plugin.pushes:
            for item in known.items:
                if item.pk not in met and self._sends(item):
                    self._send_new(item)
        log.info(
            "%s synced for %r: %d on the list there, %d of them here, %d added",
            self.plugin.name, self.user.get_username(), len(records), len(met), len(new),
        )  # fmt: skip

    def _series(self, shows: list[Record], known: Known, others: Known, removed: Known, met: set) -> list[Record]:
        """Goes over the series on their list, and gives a record for each set to add. A series there is one thing,
        and here it is as many as there are sets of it."""
        numbers = {pk: found.remote_id for pk, found in self.ids.items()}
        here, new = series.Sets(known.items, shows, numbers), []
        # Seasons that they have in a collection that syncs with nothing, or no longer have, aren't added.
        away = [series.Sets(kept.items, shows, numbers) for kept in (others, removed)]
        for show in shows:
            try:
                self._one_series(show, here.of(show), away, known, met, new)
            except SignInNeeded, Busy:
                raise
            except ServiceError:  # the log says what it answered
                met.update(item.pk for item in here.of(show))
        return new

    def _one_series(self, show: Record, sets: list, away: list, known: Known, met: set, new: list) -> None:
        seen = None
        for item in sets:
            held, before = seasons.read(item.data), self.ids.get(item.pk)
            far = before.synced.get("far") if before else None
            if not far or far["of"] != [show.version, held]:
                seen = self._watched(show) if seen is None else seen
                far = {"of": [show.version, held], **series.how_far(seen, held)}
            met.add(item.pk)
            self._agree(item, series.about(show, held, far, seasons.count(item.data)), far)
        if not (adding := self._adding(show)) or adding.add == Synced.Add.NONE:
            return
        if thrown := {number for item in away[1].of(show) for number in seasons.read(item.data)}:
            names = [series.name_of(show, number) for number in seasons.read(show.data) if number in thrown]
            self._remember(name for name in names if name not in self.link.added)  # also once the bin is emptied
        having = {number for one in (sets, *(kept.of(show) for kept in away)) for item in one
                  if known.theirs(item) for number in seasons.read(item.data)}  # fmt: skip
        more = [number for number in seasons.read(show.data) if number not in having]
        if more := [number for number in more if series.name_of(show, number) not in self.link.added]:
            far = series.how_far(self._watched(show) if seen is None else seen, more)
            new.append(series.about(show, more, far, 0))

    def _watched(self, show: Record) -> dict:
        if not show.version:
            return {}
        if time.monotonic() > self.until:
            raise OutOfTime
        return doubt.watched(self.plugin.watched(self.account, show))

    def _learn_name(self) -> None:
        """Whose account it is, when the service didn't say while it was linked."""
        if self.link.name:
            return
        try:
            self.link.name = str(self.plugin.check(self.account) or "")[:120]
        except Exception as exc:
            log.warning("%s doesn't say whose account it is (%s)", self.plugin.name, type(exc).__name__)
        Link.objects.filter(pk=self.link.pk).update(name=self.link.name)

    def _adding(self, record: Record) -> Synced | None:
        """Which collection gets this when it is new: the one for its folder, or else the one for everything."""
        return self.adding.get(record.folder) or self.adding.get("")

    def _wanted(self, record: Record) -> bool:
        if _number(record) in self.link.added:
            return False
        adding = self._adding(record)
        match adding and adding.add:
            case Synced.Add.OWNED:
                return record.owned is True
            case Synced.Add.LISTS:
                return record.owned is True or record.status not in (None, Status.WANTED)
        return False

    def _sends(self, item) -> bool:
        synced = self.synced[item.collection_id]
        return synced.send and not synced.once

    def _add(self, records: list[Record]) -> None:
        for shelf in self.shelves:
            its = [record for record in records if self._adding(record).collection_id == shelf.pk]
            if not its:
                continue
            owner = None if shelf.joint else self.user
            with transaction.atomic():
                made = bring_in(shelf, [(self.plugin.key, record) for record in its], by=self.user, owner=owner)
                Unfilled.objects.bulk_create([Unfilled(item=item, user=self.user) for item in made.added])
                self._remember(name for record in its for name in series.names_of(record) or [_number(record)])

    def _remember(self, numbers) -> None:
        """So that these aren't added again."""
        if numbers := [number for number in numbers if number]:
            self.link.added = [*self.link.added, *numbers]
            Link.objects.filter(pk=self.link.pk).update(added=self.link.added)

    def _agree(self, item, record: Record, far: dict | None = None) -> None:
        """*far* is for a set of seasons: what was worked out about it, to be kept for the next time."""
        found = self.ids.get(item.pk) or OutsideId(item=item, user=self.user, service=self.plugin.key)
        theirs = there(record)
        with transaction.atomic():
            list(held(get_user_model().objects.filter(pk=self.user.pk)))  # as history.Beside.watch_yours does
            mine = Personal.objects.filter(item=item, user=self.user).first()
            mine = mine or Personal(item=item, user=self.user)
            here = _said(mine)
            if far:
                if here["status"] == Status.READ and theirs["status"] != Status.READ:
                    theirs["status"] = ""  # halfway there may well mean that they never kept track of the rest
                if any("finished" in read for read in here["reads"]):
                    theirs["reads"] = []  # seeing one episode again isn't seeing all of it again
            if not self.plugin.every_read and theirs["reads"]:
                theirs["reads"] = every_date(here["reads"], theirs["reads"])
            told = theirs
            if self.one_way or not self.plugin.says_all:
                # It never heard what was said here, so that it says nothing doesn't mean someone took it back.
                theirs = {name: theirs[name] or here[name] for name in FIELDS}
            if not self.plugin.says_all and _same("reads", theirs["reads"], found.synced.get("there", {}).get("reads")):
                # Read once stays read there, also while someone reads it again.
                theirs["status"] = here["status"]
            agreed = settle(found.synced, here, theirs, self.plugin.whole_stars)
            if agreed != here:
                for name in FIELDS:
                    setattr(mine, name, agreed[name] or ([] if name == "reads" else None if name != "status" else ""))
                mine.times = max(mine.times, record.read_count, sum("finished" in read for read in mine.reads))
            if record.review and not mine.review:
                mine.review = record.review
            if mine.pk or any(agreed.values()) or mine.review:
                mine.save()
        says = {"here": agreed, "there": theirs}
        if far:
            says["far"] = far
        if self.owns:
            before = found.remote_id == SENT or found.synced.get("sent", False)
            if far and (old := found.synced.get("far")) and old["of"][1] != far["of"][1]:
                before = False  # someone changed which seasons are in it
            sent = record.owned or before
            copy, told_as = self.plugin.copy_of(self._record(item, agreed)), found.synced.get("copy")
            # They filled in more about their copy since it was sent. What they put there themselves is left alone.
            again = record.owned and told_as is not None and copy not in ("", told_as)
            if (not sent or again) and self._has(item):
                try:
                    if self._push(item, agreed, record.source_id):
                        sent, told_as = True, copy
                except Full:
                    self.left += not sent
            says["sent"] = sent
            says |= {"copy": told_as} if told_as is not None else {}
        elif self._sends(item) and not self.one_way:
            # What it has no room for would differ every time, so that only goes when it is new.
            heard = found.synced.get("told", False) and found.synced["here"] == agreed
            against = theirs if heard else told
            if any(not _same(name, agreed[name], against[name], self.plugin.whole_stars) for name in FIELDS):
                try:
                    self._push(item, agreed, record.source_id)
                    says["there"], heard = agreed, True
                except Full:
                    self.left += 1
            if heard and not self.plugin.says_all:
                says["told"] = True
        if (found.synced, found.remote_id) != (says, record.source_id[:80]):
            found.synced, found.remote_id = says, record.source_id[:80]
            found.save()

    def _send_new(self, item) -> None:
        """Something here that isn't on their list. It only goes when this person said something about it, or has it
        where that is what the service keeps."""
        found = self.ids.get(item.pk)
        asked_as = [item.title, item.identifier, item.source_id, *seasons.read(item.data)]
        if found and found.synced.get("asked_as") == asked_as:
            if found.synced["asked"] > (timezone.now() - ASK_AGAIN).isoformat():
                return
        if found and found.remote_id and (found.synced or self.keeps):
            return  # it was there and they took it off, so it stays off
        mine = Personal.objects.filter(item=item, user=self.user).first()
        if not (self._has(item) if self.keeps else mine and mine.status):
            return
        said = _said(mine or Personal())
        try:
            remote_id = self._push(item, said, "")
        except Full:  # nothing is remembered, so that it goes once there is room
            self.left += 1
            return
        if self.owns:
            remote_id = remote_id and SENT
        synced = {"copy": self.plugin.copy_of(self._record(item, said))} if self.owns else {"here": said, "there": said}
        if synced and not self.plugin.says_all:
            synced["told"] = True
        if not remote_id:
            synced = {"asked": timezone.now().isoformat(), "asked_as": asked_as}
        OutsideId.objects.update_or_create(
            item=item, user=self.user, service=self.plugin.key, defaults={"remote_id": remote_id, "synced": synced}
        )

    def _has(self, item) -> bool:
        """Whether it goes in their collection over there: their own things, and those of everyone they share with."""
        return self._sends(item) and item.belongs_to in (self.user, None)

    def _push(self, item, said: dict, remote_id: str) -> str:
        if time.monotonic() > self.until:
            raise OutOfTime
        record = self._record(item, said, remote_id)
        if (room := self.plugin.room(record)) in self.full:
            raise Full(self.plugin.name)  # caught where it is counted
        try:
            return self.plugin.push(self.account, record)[:80]
        except Full:
            self.full.add(room)
            raise

    def _record(self, item, said: dict, remote_id: str = "") -> Record:
        return _record_of(item, said, remote_id, self.user, self.synced[item.collection_id].folder)

    @property
    def problem(self) -> str:
        """What to tell someone whose account over there is full."""
        if not self.left:
            return ""
        return ngettext(
            "%(name)s takes no more, because your account there is full. %(left)s thing from here isn't on it. "
            "The rest still syncs.",
            "%(name)s takes no more, because your account there is full. %(left)s things from here aren't on it. "
            "The rest still syncs.",
            self.left,
        ) % {"name": self.plugin.name, "left": self.left}


def sync(link: Link) -> None:
    """One turn for one account. Says how it went on the link itself, and never raises."""
    plugin, now = loaded().plugins.get(link.connection.service), timezone.now()
    problem, wait, asked_for = "", EVERY, link.next_at
    try:
        if not plugin or not plugin.pulls:
            raise ServiceError(_("This server doesn't have the plugin for it any more."))
        turn = Turn(link, plugin, time.monotonic() + LONGEST)
        if turn.shelves:
            turn.run()
            problem = turn.problem
            link.synced_at = now
            link.synced.filter(pk__in=[synced.pk for synced in turn.synced.values() if synced.once]).update(done_at=now)
            if not link.active.exists():
                wait = None
        elif not turn.synced:
            wait = None
    except OutOfTime:
        wait = SOON
    except SignInNeeded as exc:
        problem, wait = str(exc), None
    except Busy as exc:
        wait = max(SOON, timedelta(seconds=min(exc.wait, 86400)))
    except ServiceError as exc:
        problem = str(exc)
    except Exception:
        log.exception("%s could not be synced", link.connection.service)
        problem = _("Something went wrong. The server's log says what.")
    if problem:
        log.warning(
            "%s could not be synced for %r: %s", link.connection.service, link.connection.user.username, problem
        )
    # Someone can unlink the account during a run, link it again with other tokens, or add a collection and so ask
    # for another run. That then stands.
    held = link.connection
    link.problem, link.next_at = problem[:300], None if wait is None else timezone.now() + wait
    if Connection.objects.filter(pk=held.pk, secret=held.secret).update(state=held.state):
        Link.objects.filter(pk=link.pk).update(problem=link.problem, synced_at=link.synced_at)
        Link.objects.filter(pk=link.pk, next_at=asked_for).update(next_at=link.next_at)


@jobs.every(minutes=1)
def sync_accounts() -> None:
    until = time.monotonic() + LONGEST
    due = Link.objects.filter(next_at__lte=timezone.now(), connection__user__is_active=True)
    for link in due.select_related("connection__user").order_by("next_at"):
        sync(link)
        if time.monotonic() > until:
            return
