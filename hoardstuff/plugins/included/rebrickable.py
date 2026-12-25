import csv
import gzip
import io
import time
from functools import lru_cache
from urllib.parse import quote

from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from hoardstuff.plugins import (
    PAGE,
    Account,
    Candidate,
    LookupKey,
    Member,
    Plugin,
    Record,
    ServiceError,
    SourceError,
    WholeSeries,
    Words,
    ask,
    fetch,
    filled,
    plain_name,
    terms,
    whole,
)

MOST = 60 * 1024 * 1024  # unpacked
USERS = "https://rebrickable.com/api/v3/users"
AT_ONCE = 500  # sets on a page
STEPS = "https://raetha.github.io/hoardstuff/guide/keys.html#rebrickable"
PAUSE = 1  # second between requests, which is what it allows


@lru_cache(maxsize=4)
def _rows(packed: bytes) -> list[dict]:
    try:
        with gzip.open(io.BytesIO(packed)) as file:
            text = file.read(MOST + 1)
    except (OSError, EOFError) as exc:
        raise SourceError(_("Rebrickable sent something that can't be read.")) from exc
    if len(text) > MOST:
        raise SourceError(_("Rebrickable sent more than expected."))
    return list(csv.DictReader(io.StringIO(text.decode("utf-8-sig"))))


class Rebrickable(Plugin):
    """LEGO sets from the lists that Rebrickable makes every day for anyone to use. They need no key, and what
    people look for never leaves the server."""

    key, name, kinds = "rebrickable", "Rebrickable", ("lego",)
    about = gettext_lazy("LEGO sets by name or number, with pictures and pieces.")
    rank = 20
    # Looking sets up doesn't use it: it is there for RebrickableCollection.
    lookup_key = LookupKey(
        gettext_lazy("Looking sets up needs no key. With one, people can link their account with just their password."),
        STEPS,
        needed=False,
    )

    @classmethod
    def _list(cls, name: str) -> list[dict]:
        packed = fetch(cls.name, f"https://cdn.rebrickable.com/media/downloads/{name}.csv.gz")
        return _rows(packed) if packed else []

    @classmethod
    def _themes(cls) -> dict[str, list[str]]:
        """Each theme's name with those above it, the widest first."""
        known, found = {row["id"]: row for row in cls._list("themes")}, {}
        for number, row in known.items():
            names = []
            while row and len(names) < 6:
                names.insert(0, row["name"])
                row = known.get(row["parent_id"])
            found[number] = names
        return found

    @classmethod
    def search(cls, words: Words, kind: str = "", page: int = 1) -> list[Candidate]:
        wanted = [word.casefold() for word in terms(words.title or words.text) if word.casefold() != "lego"]
        number, theme = words.number.strip().casefold(), words.maker.strip().casefold()
        if not (wanted or number or theme or words.year):
            return []
        themes, found = cls._themes(), []
        for row in cls._list("sets"):
            names, code = themes.get(row["theme_id"], []), row["set_num"].casefold()
            text = f"{code} {row['name']} {' '.join(names)}".casefold()
            if number and number not in (code, code.partition("-")[0]):
                continue
            if words.year and row["year"] != str(words.year) or theme not in " ".join(names).casefold():
                continue
            if all(word in text for word in wanted):
                exact = code.partition("-")[0] in wanted or code in wanted
                in_name = all(word in row["name"].casefold() for word in wanted)
                # What has no pieces is a book, a key ring or a bundle.
                found.append(((not exact, row["num_parts"] == "0", not in_name, -int(row["year"] or 0)), row))
        found.sort(key=lambda pair: pair[0])
        return [cls._set(row, themes) for _, row in found[(page - 1) * PAGE : page * PAGE]]

    @classmethod
    def by_id(cls, source_id: str, kind: str) -> Candidate | None:
        row = next((row for row in cls._list("sets") if row["set_num"] == source_id), None)
        return cls._set(row, cls._themes()) if row else None

    @classmethod
    def enrich(cls, found: Candidate) -> Candidate:
        """Counts the minifigures, which are in lists of their own."""
        versions = [row for row in cls._list("inventories") if row["set_num"] == found.source_id]
        if versions:
            newest = max(versions, key=lambda row: int(row["version"]))["id"]
            figures = [row for row in cls._list("inventory_minifigs") if row["inventory_id"] == newest]
            found.data["minifigs"] = sum(int(row["quantity"]) for row in figures) or None
        return found

    @classmethod
    def everything_of(cls, maker: str, things: list[Candidate], kind: str) -> WholeSeries | None:
        """Every set of a theme. One that is itself inside another counts too, for lists that name it by itself."""
        wanted, themes = plain_name(maker), cls._themes()
        within = {number: 0 for number, names in themes.items() if plain_name(names[0]) == wanted}
        if not within:
            named = ((number, [plain_name(name) for name in names]) for number, names in themes.items())
            within = {number: names.index(wanted) for number, names in named if wanted in names}
        top = min(within, key=lambda number: len(themes[number]), default="")
        members = [
            Member(
                row["name"], row["set_num"], row["set_num"].removesuffix("-1"), date=row["year"],
                # What has no pieces is a book, a key ring or a bundle.
                beside=not whole(row["num_parts"]),
                part=" > ".join(themes[row["theme_id"]][within[row["theme_id"]] + 1 :]),
                cover_url=picture if (picture := row.get("img_url") or "").startswith("https://") else "",
                source_url=f"https://rebrickable.com/sets/{quote(row['set_num'])}/",
            )
            for row in cls._list("sets") if row["theme_id"] in within
        ]  # fmt: skip
        return WholeSeries(maker, members, source_url=f"https://rebrickable.com/sets/?theme={quote(top)}")

    @classmethod
    def _set(cls, row: dict, themes: dict) -> Candidate:
        names, picture = themes.get(row["theme_id"], []), row.get("img_url") or ""
        return Candidate(
            title=row["name"],
            maker=names[0] if names else "",
            year=whole(row["year"]),
            data={
                "release": row["set_num"],  # only shown among the results
                "set_number": row["set_num"],
                "pieces": whole(row["num_parts"]) or None,
                "subtheme": " > ".join(names[1:]),
            },
            cover_url=picture if picture.startswith("https://") else "",
            source=cls.key,
            source_id=row["set_num"],
            source_url=f"https://rebrickable.com/sets/{quote(row['set_num'])}/",
        )


class RebrickableCollection(Plugin):
    """Someone's set lists there. HoardStuff adds sets to them, and never takes one away or moves it."""

    key, name, kinds = "rebrickable-collection", "Rebrickable", ("lego",)
    about = gettext_lazy("Keeps your sets the same here and there, by set list if you like.")
    key_help = gettext_lazy("A key of your own, which is free.")
    key_link = STEPS
    server_key = "rebrickable"
    reads = gettext_lazy("Your set lists, and the sets in them with how many you have.")
    changes = gettext_lazy("Adds the sets you have here to a set list. Takes nothing away.")
    details_from = "rebrickable"
    sends = "owned"

    def log_in(self, key, username, password):
        key = key.replace(" ", "")  # with a space in it, it would be read as a key and a token later on
        asked = {"username": username, "password": password}
        answer = self._send("_token/", self.usable_key(key), form=asked, statuses=(200, 201))
        if not (token := answer.get("user_token")):
            raise ServiceError(_("%(name)s sent something that can't be read.") % {"name": self.name})
        return f"{key} {token}"

    def check(self, account):
        return self._mine(account, "profile/").get("username") or ""

    def folders(self, account):
        return {str(one["id"]): one["name"] for one in self._all(account, "setlists/")}

    def pull(self, account):
        for one in self._all(account, "sets/"):
            found = one["set"]
            yield Record(
                title=found["name"],
                year=found.get("year") or None,
                data=filled(set_number=found["set_num"], pieces=found.get("num_parts") or None),
                folder=str(one.get("list_id") or ""),
                owned=True,
                copies=one.get("quantity") or 1,
                ids={"lego": found["set_num"]},
                source_id=found["set_num"],
            )

    def push(self, account, record):
        number = record.source_id or record.ids.get("lego", "")
        if not number:
            return ""
        time.sleep(PAUSE)
        there = self._mine(account, "sets/", params={"set_num": number}).get("results") or []
        if any(one["set"]["set_num"] == number for one in there):
            return number  # whichever list it is in
        time.sleep(PAUSE)
        where = f"setlists/{int(record.folder)}/sets/" if record.folder else "sets/"
        asked = {"set_num": number, "quantity": max(1, record.copies)}
        # It answers 400 or 404 for a set it doesn't know.
        made = self._mine(account, where, form=asked, statuses=(200, 201, 400, 404))
        return number if made.get("set") or made.get("set_num") else ""

    def _all(self, account: Account, what: str):
        page = 1
        while True:
            found = self._mine(account, what, params={"page": page, "page_size": AT_ONCE})
            yield from found.get("results") or []
            if not found.get("next"):
                return
            page += 1
            time.sleep(PAUSE)

    def _mine(self, account: Account, what: str, **more) -> dict:
        key, _space, token = account.secret.partition(" ")
        return self._send(f"{quote(token, safe='')}/{what}", self.usable_key(key), hide=quote(token, safe=""), **more)

    def _send(self, what: str, key: str, **more) -> dict:
        found = ask(self.name, f"{USERS}/{what}", headers={"Authorization": f"key {key}"}, **more)
        if not isinstance(found, dict | list | None):
            raise ServiceError(_("%(name)s sent something that can't be read.") % {"name": self.name})
        # What was added comes back in a list when several were asked for.
        return (found[0] if isinstance(found, list) and found else found) or {}
