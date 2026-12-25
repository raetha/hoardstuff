import json
import re

from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from hoardstuff.plugins import (
    PAGE,
    Account,
    Busy,
    Candidate,
    LookupKey,
    Plugin,
    Record,
    ServiceError,
    SignInNeeded,
    SourceError,
    Words,
    ask,
    fetch,
    filled,
    identifier,
    rating,
    read_json,
    terms,
)

API = "https://brickset.com/api/v3.asmx"
STEPS = "https://raetha.github.io/hoardstuff/guide/keys.html#brickset"
AT_ONCE = 500  # sets on a page, the most it gives
USED_UP = 6 * 60 * 60  # seconds to leave it alone after a hundred questions in a day
MOST_COPIES = 999


class Brickset(Plugin):
    """LEGO sets, for whoever has a key. It allows 100 questions a day."""

    key, name, kinds = "brickset", "Brickset", ("lego",)
    about = gettext_lazy("LEGO sets, with barcodes, minifigures and ages.")
    rank = 10
    lookup_key = LookupKey(
        gettext_lazy("Barcodes, minifigures and ages for LEGO sets."),
        STEPS,
    )

    @classmethod
    def _sets(cls, **asked) -> list[Candidate]:
        params = {"apiKey": cls.lookup_login()[1], "userHash": "", "params": json.dumps(asked)}
        answer = read_json(cls.name, fetch(cls.name, f"{API}/getSets", params))
        if answer.get("status") == "error":
            raise SourceError(_("Brickset says: %(error)s.") % {"error": str(answer.get("message") or "error")[:100]})
        return [cls._set(found) for found in answer.get("sets") or [] if found.get("name")]

    @classmethod
    def search(cls, words: Words, kind: str = "", page: int = 1) -> list[Candidate]:
        text = " ".join(word for word in terms(words.title or words.text) if word.casefold() != "lego")
        number = words.number.strip()
        if re.fullmatch(r"\w+-\d+", number):
            return cls._sets(setNumber=number)
        asked = {"query": number or text, "theme": words.maker, "year": str(words.year or "")}
        asked = {name: value for name, value in asked.items() if value}
        if not asked:
            return []
        found = cls._sets(**asked, pageSize=PAGE, pageNumber=page)
        # It looks for the number in names too.
        wanted = number or text
        return sorted(found, key=lambda one: one.source_id.partition("-")[0] != wanted)

    @classmethod
    def by_id(cls, source_id: str, kind: str) -> Candidate | None:
        if not cls.ready():
            raise SourceError(_("%(name)s needs a key.") % {"name": cls.name})
        return next(iter(cls._sets(setNumber=source_id)), None)

    @classmethod
    def _set(cls, found: dict) -> Candidate:
        number = f"{found.get('number')}-{found.get('numberVariant') or 1}"
        codes, picture = found.get("barcode") or {}, found.get("image") or {}
        return Candidate(
            title=found["name"],
            maker=found.get("theme") or "",
            year=found.get("year"),
            identifier=next((code for name in ("EAN", "UPC") if (code := identifier(codes.get(name) or ""))), ""),
            data={
                "release": number,  # only shown among the results
                "set_number": number,
                "pieces": found.get("pieces"),
                "minifigs": found.get("minifigs"),
                "subtheme": found.get("subtheme") or "",
                "min_age": (found.get("ageRange") or {}).get("min"),
            },
            cover_url=picture.get("thumbnailURL") or picture.get("imageURL") or "",
            cover_full=picture.get("imageURL") or "",
            source=cls.key,
            source_id=number,
            source_url=found.get("bricksetURL") or "",
        )


class BricksetCollection(Plugin):
    """The sets someone has there. HoardStuff adds sets and rates them, and never takes one away."""

    key, name, kinds = "brickset-collection", "Brickset", ("lego",)
    about = gettext_lazy("Keeps your sets and your ratings the same here and there.")
    key_help = gettext_lazy("A key of your own, which is free.")
    key_link = STEPS
    server_key = "brickset"
    own_key = gettext_lazy(
        "Brickset answers 100 questions a day for each key, and syncing takes 24 of those for each person. Do several "
        "of you sync, or do you have a lot of sets? Then a key of your own keeps you from waiting for the others."
    )
    reads = gettext_lazy("The sets you own, with how many, your ratings and your notes.")
    changes = gettext_lazy("Marks the sets you have here as owned, and changes ratings. Takes nothing away.")
    details_from = "rebrickable"  # which knows the same numbers, and doesn't count how often it is asked
    sends = "both"
    whole_stars = True
    says_all = False

    def log_in(self, key, username, password):
        key = key.replace(" ", "")
        found = self._ask("login", apiKey=self.usable_key(key), username=username, password=password).get("hash")
        if not found:
            raise ServiceError(_("%(name)s sent something that can't be read.") % {"name": self.name})
        return f"{key} {found} {username}"  # it never says whose account it is

    def check(self, account):
        self._mine(account, "checkUserHash")
        return account.secret.split(" ", 2)[2]

    def pull(self, account):
        page = 1
        while True:
            answer = self._sets(account, owned=1, pageSize=AT_ONCE, pageNumber=page)
            sets = answer.get("sets") or []
            yield from (owned(one) for one in sets if one.get("name"))
            if not sets or page * AT_ONCE >= (answer.get("matches") or 0):
                return
            page += 1

    def push(self, account, record):
        number = record.source_id or record.ids.get("lego", "")
        found = self._sets(account, setNumber=number).get("sets") if number else None
        if not found:
            return ""
        there = found[0].get("collection") or {}
        change = {}
        if not there.get("owned") and not record.source_id:
            change = {"own": 1, "qtyOwned": min(max(1, record.copies), MOST_COPIES)}
        stars = min(5, max(1, round(record.rating))) if record.rating else 0
        if stars and stars != there.get("rating"):
            change["rating"] = stars
        if change:
            self._mine(account, "setCollection", SetID=found[0]["setID"], params=json.dumps(change))
        return number

    def _sets(self, account: Account, **asked) -> dict:
        return self._mine(account, "getSets", params=json.dumps(asked))

    def _mine(self, account: Account, what: str, **more) -> dict:
        key, found, _name = account.secret.split(" ", 2)
        return self._ask(what, apiKey=self.usable_key(key), userHash=found, **more)

    def _ask(self, what: str, **asked) -> dict:
        """In the body, since an address with a password in it could end up in someone's log."""
        answer = ask(self.name, f"{API}/{what}", form=asked)
        if not isinstance(answer, dict):
            raise ServiceError(_("%(name)s sent something that can't be read.") % {"name": self.name})
        if answer.get("status") != "error":
            return answer
        said = str(answer.get("message") or "error")[:100]
        if "limit" in said.casefold():
            raise Busy(_("%(name)s has had too many requests for now.") % {"name": self.name}, USED_UP)
        kind = SignInNeeded if "invalid" in said.casefold() else ServiceError
        raise kind(_("Brickset says: %(error)s.") % {"error": said.rstrip(".")})


def owned(found: dict) -> Record:
    about, mine = Brickset._set(found), found.get("collection") or {}
    return Record(
        title=about.title,
        maker=about.maker,
        year=about.year,
        identifier=about.identifier,
        data=filled(**{name: value for name, value in about.data.items() if name != "release"}),
        owned=True,
        copies=mine.get("qtyOwned") or 1,
        notes=mine.get("notes") or "",
        rating=rating(str(mine.get("rating") or "")),
        ids={"lego": about.source_id},
        source_id=about.source_id,
    )
