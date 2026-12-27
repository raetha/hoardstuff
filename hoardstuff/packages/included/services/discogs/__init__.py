"""Discogs: what is on a release, and someone's collection there.

Its terms (https://support.discogs.com/hc/en-us/articles/360009334593) decide a few things here. Facts about releases
are CC0. Pictures, prices and what is in someone's collection are not: they may not be used commercially. So pictures
aren't taken, prices aren't asked for, and an answer isn't kept for longer than six hours."""

import re
import time
from urllib.parse import quote

from hoardstuff.plugins import (
    PAGE,
    Account,
    Candidate,
    LookupKey,
    Plugin,
    Record,
    SecretSignIn,
    ServiceError,
    SignInNeeded,
    SourceError,
    Words,
    ask,
    fetch,
    filled,
    gettext_lazy,
    identifier,
    joined,
    rating,
    read_json,
    read_rows,
    several,
    signed,
    whole,
    year,
)
from hoardstuff.plugins import gettext as _

API = "https://api.discogs.com"
SITE = "https://www.discogs.com"
KEEP = 6 * 60 * 60  # seconds
MOST = 100  # things on a page
PAUSE = 1  # second between requests, since it allows 60 a minute
UNCATEGORIZED = "1"  # the folder that every collection has
MOST_COPIES = 10  # of one thing that are added
STEPS = "https://raetha.github.io/hoardstuff/guide/keys.html#discogs"
GRADES = [  # Discogs' grades, best first
    ("new", ("mint (m)",)),
    ("fine", ("near mint",)),
    ("good", ("very good",)),
    ("worn", ("good", "fair")),
    ("damaged", ("poor",)),
]
EDITIONS = {  # what it says about a format that tells one pressing from another. The rest is "Album", "Stereo" and such
    "reissue", "repress", "remastered", "limited edition", "deluxe edition", "special edition", "club edition",
    "numbered", "promo", "test pressing", "white label", "picture disc", "unofficial release", "mispress",
}  # fmt: skip


class Discogs(Plugin):
    key, name, kinds = "discogs", "Discogs", ("music",)
    about = gettext_lazy("Your collection, with its folders and grades.")
    rank = 20
    offered = True
    credit = gettext_lazy("Data provided by Discogs.")
    lookup_key = LookupKey(
        gettext_lazy(
            "Pressings that MusicBrainz doesn't have. Free: create an application there. Discogs calls the two parts "
            "consumer key and consumer secret."
        ),
        STEPS,
        has_id=True,
    )
    file_help = gettext_lazy("On your Collection page: the settings at the top right, then Export my collection.")

    def recognises(self, file):
        return file.has("Artist", "Title", "release_id")

    def read_file(self, file):
        return read_rows(self.key, file, record_of)

    # ---- looking releases up

    @classmethod
    def _way_in(cls) -> str:
        """Since December 2026 it answers nobody without one. Whoever linked their account with a token of their own
        needs no key beside it."""
        client, secret = cls.lookup_login()
        if client and secret:
            return f"Discogs key={client}, secret={secret}"
        token = cls.linked_secret("discogs-collection")
        return f"Discogs token={token}" if token and " " not in token else ""

    @classmethod
    def ready(cls) -> bool:
        return bool(cls._way_in())

    @classmethod
    def _ask(cls, what: str, **params) -> dict:
        if not (way_in := cls._way_in()):
            raise SourceError(_("%(name)s needs a key.") % {"name": cls.name})
        headers = {"Authorization": way_in}
        return read_json(cls.name, fetch(cls.name, f"{API}/{what}", params, headers, pace=PAUSE, keep=KEEP))

    @classmethod
    def _found(cls, page: int = 1, **asked) -> list[Candidate]:
        asked = {"type": "release", "per_page": PAGE, "page": page, **filled(**asked)}
        return [cls._listed(one) for one in cls._ask("database/search", **asked).get("results") or []]

    @classmethod
    def by_identifier(cls, code: str, kind: str = "") -> list[Candidate]:
        # A UPC is sometimes entered there with the leading zero of its EAN form.
        found = cls._found(barcode=code) or (cls._found(barcode=f"0{code}") if len(code) == 12 else [])
        for one in found:
            one.identifier, one.exact = code, True
        return found

    @classmethod
    def search(cls, words: Words, kind: str = "", page: int = 1) -> list[Candidate]:
        asked = {
            "q": words.text, "release_title": words.title, "artist": words.maker, "label": words.publisher,
            "year": words.year,
        }  # fmt: skip
        return cls._found(page=page, **asked) if any(asked.values()) else []

    @classmethod
    def by_id(cls, source_id: str, kind: str = "") -> Candidate | None:
        release = cls._ask(f"releases/{int(source_id)}")
        return cls._release(release) if release.get("id") else None

    @classmethod
    def enrich(cls, found: Candidate) -> Candidate:
        """A list doesn't have the tracks, or the artist apart from the title."""
        if "tracks" in found.data:
            return found
        closer = cls.by_id(found.source_id)
        if not closer:
            return found
        closer.identifier, closer.exact = found.identifier or closer.identifier, found.exact
        return closer

    @classmethod
    def _listed(cls, one: dict) -> Candidate:
        maker, _dash, title = one.get("title", "").partition(" - ")
        codes = [code for text in one.get("barcode") or [] if (code := identifier(text))]
        return Candidate(
            title=title or maker,
            maker=name_of(maker) if title else "",
            year=year(str(one.get("year") or "")),
            identifier=next(iter(codes), ""),
            data={
                "format": music_format(", ".join(one.get("format") or [])),
                "edition": edition(one.get("format") or []),
                "label": joined(one.get("label") or [], 1),
                "catalogue_number": one.get("catno") or "",
                "country": one.get("country") or "",
            },
            source=cls.key,
            source_id=str(one["id"]),
            source_url=f"{SITE}/release/{int(one['id'])}",
        )

    @classmethod
    def _release(cls, release: dict) -> Candidate:
        labels, formats = release.get("labels") or [], release.get("formats") or []
        codes = [one.get("value") or "" for one in release.get("identifiers") or [] if one.get("type") == "Barcode"]
        cover = cls._cover(release["id"])
        return Candidate(
            title=release.get("title", ""),
            maker=artists_of(release),
            year=release.get("year") or None,
            identifier=next((code for text in codes if (code := identifier(text))), ""),
            data={
                **facts_of(labels, formats),
                "country": release.get("country") or "",
                "genre": several([*(release.get("genres") or []), *(release.get("styles") or [])]),
                "tracks": tracks_of(release.get("tracklist") or []),
            },
            cover_url=f"{cover}/front-500" if cover else "",
            cover_full=f"{cover}/front-1200" if cover else "",
            source=cls.key,
            source_id=str(release["id"]),
            source_url=f"{SITE}/release/{int(release['id'])}",
        )

    @classmethod
    def _cover(cls, release: int) -> str:
        """Where the Cover Art Archive has its cover, if MusicBrainz knows which of its own releases this is."""
        asked = {"resource": f"{SITE}/release/{int(release)}", "inc": "release-rels", "fmt": "json"}
        try:
            body = fetch("MusicBrainz", "https://musicbrainz.org/ws/2/url", asked, pace=1)
            known = read_json("MusicBrainz", body).get("relations") or []
        except SourceError:
            return ""  # without a cover, the rest is still worth having
        number = next((one["release"]["id"] for one in known if one.get("release")), "")
        return f"https://coverartarchive.org/release/{quote(number)}" if number else ""


class DiscogsCollection(Plugin):
    """Someone's collection there. HoardStuff adds to it and rates, and never takes anything away or moves it."""

    key, name, kinds = "discogs-collection", "Discogs", ("music",)
    about = gettext_lazy("Keeps your records and your ratings the same here and there, by folder if you like.")
    key_help = gettext_lazy(
        "A personal access token, which lets HoardStuff into your account until you make a new one there."
    )
    key_link = STEPS
    key_page = f"{SITE}/settings/developers"
    key_steps = gettext_lazy("Choose Generate new token.")
    server_key = "discogs"
    reads = gettext_lazy("The records in your collection, with their folder, rating, grade and notes.")
    changes = gettext_lazy(
        "Adds the records you have here to your collection, and changes ratings. Takes nothing away."
    )
    details_from = "discogs"
    sends = "both"
    whole_stars = True
    says_all = False

    @property
    def signin(self) -> SecretSignIn | None:
        """Only with an application of the server's own: Discogs wants its secret, and HoardStuff's would be public."""
        client, secret = self.server_login("discogs")
        if not client or not secret:
            return None
        return SecretSignIn(
            client, secret,
            start=f"{API}/oauth/request_token",
            approve=f"{SITE}/oauth/authorize",
            token=f"{API}/oauth/access_token",
        )  # fmt: skip

    def check(self, account):
        account.state["user"] = self._ask(account, "oauth/identity")["username"]
        return account.state["user"]

    def folders(self, account):
        found = self._mine(account, "folders").get("folders") or []
        # Folder 0 is everything, and nothing can be put in it.
        account.state["folders"] = {str(one["id"]): one["name"] for one in found if one["id"]}
        return account.state["folders"]

    def pull(self, account):
        fields = {one["id"]: one["name"] for one in self._mine(account, "fields").get("fields") or []}
        copies, page = {}, 1
        while True:
            asked = {"page": page, "per_page": MOST, "sort": "added", "sort_order": "asc"}
            answer = self._mine(account, "folders/0/releases", params=asked)
            for one in answer.get("releases") or []:
                copies.setdefault((one.get("folder_id"), one["id"]), {})[one["instance_id"]] = one
            if page >= answer["pagination"]["pages"]:
                break
            page += 1
            time.sleep(PAUSE)
        names = account.state.get("folders", {})
        for same in copies.values():
            yield owned(list(same.values()), fields, names)

    def push(self, account, record):
        release = record.source_id or record.ids.get("discogs") or self._find(account, record)
        if not release:
            return ""
        there = self._pause(account, f"releases/{int(release)}").get("releases") or []
        if not there and record.source_id:
            return record.source_id  # taken away there since
        if not there:
            folder = record.folder if record.folder in account.state.get("folders", {}) else UNCATEGORIZED
            for _copy in range(min(max(1, record.copies), MOST_COPIES)):
                new = self._pause(account, f"folders/{int(folder)}/releases/{int(release)}", method="POST")
                if not new:
                    return ""  # it no longer has this release
                there.append({"folder_id": int(folder), "instance_id": new["instance_id"], "rating": 0})
        stars = min(5, max(1, round(record.rating))) if record.rating else None
        for one in there:
            if stars and stars != one.get("rating"):
                what = f"folders/{int(one['folder_id'])}/releases/{int(release)}/instances/{int(one['instance_id'])}"
                self._pause(account, what, json={"rating": stars})
        return str(release)

    def _find(self, account, record) -> str:
        """The release's number, only when there is no doubt which it is: one barcode often has many pressings."""
        code, number = identifier(record.identifier) or "", record.data.get("catalogue_number") or ""
        if not code and not (number and record.maker):
            return ""
        asked = {"type": "release", "per_page": MOST, **({"barcode": code} if code else {"artist": record.maker})}
        time.sleep(PAUSE)
        found = self._ask(account, "database/search", params=asked | ({"catno": number} if not code else {}))
        found = found.get("results") or []
        data = record.data
        for ours, theirs in (
            (data.get("format"), lambda one: music_format(", ".join(one.get("format") or []))),
            (_plain(number), lambda one: _plain(one.get("catno"))),
            (_plain(data.get("country")), lambda one: _plain(one.get("country"))),
            (str(record.year or ""), lambda one: str(one.get("year"))),
        ):
            if ours and len(found) > 1:
                found = [one for one in found if theirs(one) == ours]
        return str(found[0]["id"]) if len(found) == 1 else ""

    def _mine(self, account, what: str, **more) -> dict:
        user = account.state.get("user") or self.check(account)
        return self._ask(account, f"users/{quote(user, safe='')}/collection/{what}", **more)

    def _pause(self, account, what: str, **more) -> dict:
        time.sleep(PAUSE)
        return self._mine(account, what, **more)

    def _ask(self, account: Account, what: str, **more) -> dict:
        """What it answers, or nothing for what isn't there."""
        token, _space, secret = account.secret.strip().partition(" ")
        if secret:  # someone who said yes there
            client, client_secret = self.server_login("discogs")
            if not client or not client_secret:
                raise SignInNeeded(_("This server no longer has a Discogs key. Link your account again."))
            header = signed(client, client_secret, token, secret)
        else:
            header = f"Discogs token={token}"
        found = ask(
            self.name, f"{API}/{what}", headers={"Authorization": header}, statuses=(200, 201, 204, 404), **more
        )  # fmt: skip
        if found is not None and not isinstance(found, dict):
            raise ServiceError(_("%(name)s sent something that can't be read.") % {"name": self.name})
        return found if found and set(found) != {"message"} else {}


def record_of(row: dict, line: int) -> Record:
    form = row.get("Format", "")
    return Record(
        title=row["Title"],
        line=line,
        maker=name_of(row["Artist"]),
        year=year(row.get("Released", "")),
        data=filled(
            format=music_format(form),
            label=row.get("Label", ""),
            catalogue_number=row.get("Catalog#", ""),
            discs=whole(match[1]) if (match := re.match(r"(\d+)\s*x", form)) else None,
        ),
        group=row.get("CollectionFolder", ""),
        owned=True,
        condition=condition(row.get("Collection Media Condition", "")),
        notes=notes_of(row.get("Collection Notes", ""), row.get("Collection Sleeve Condition", "")),
        rating=rating(row.get("Rating", "")),
        source_id=row["release_id"],
    )


def owned(copies: list[dict], fields: dict[int, str], folders: dict[str, str]) -> Record:
    """One release in one folder, of which someone may have several copies."""
    release, folder = copies[0]["basic_information"], str(copies[0].get("folder_id") or "")
    said = {}
    for copy in copies:
        for note in copy.get("notes") or []:
            said.setdefault(fields.get(note["field_id"], ""), note["value"])
    return Record(
        title=release["title"],
        maker=artists_of(release),
        year=release.get("year") or None,
        data=filled(**facts_of(release.get("labels") or [], release.get("formats") or [])),
        group=folders.get(folder, ""),
        folder=folder,
        owned=True,
        copies=len(copies),
        condition=condition(said.get("Media Condition", "")),
        notes=notes_of(said.get("Notes", ""), said.get("Sleeve Condition", "")),
        rating=rating(str(max(copy.get("rating") or 0 for copy in copies))),
        ids={"discogs": str(release["id"])},
        source_id=str(release["id"]),
    )


def _plain(text) -> str:
    return re.sub(r"[\W_]+", "", str(text or "").lower())


def name_of(artist: str) -> str:
    """Artists who share a name are told apart by a number: "Nirvana (2)". A star says it is spelled otherwise."""
    return re.sub(r"\s\(\d+\)(?=\W|$)|\*(?=\W|$)", "", artist).strip()


def artists_of(release: dict) -> str:
    """As it says on the cover: "Simon & Garfunkel", "Miles Davis, John Coltrane"."""
    said, artists = "", release.get("artists") or []
    for number, artist in enumerate(artists, 1):
        join = (artist.get("join") or ",").strip()
        said += name_of(artist.get("anv") or artist.get("name") or "")
        if number < len(artists):
            said += ", " if join == "," else f" {join} "
    return said


def facts_of(labels: list[dict], formats: list[dict]) -> dict:
    kinds = [f"{one.get('name', '')}, {', '.join(one.get('descriptions') or [])}" for one in formats]
    discs = [
        whole(str(one.get("qty") or "")) or 0 for one in formats if one.get("name") not in ("Box Set", "All Media")
    ]
    about = [text for one in formats for text in (*(one.get("descriptions") or []), one.get("text") or "")]
    return {
        "format": music_format(", ".join(kinds)),
        "edition": edition(about, [one.get("text") for one in formats]),
        "label": joined(name_of(one.get("name") or "") for one in labels),
        "catalogue_number": joined((one.get("catno") for one in labels if one.get("catno") != "none"), 2),
        "discs": sum(discs) or None,
    }


def edition(descriptions: list[str], more=()) -> str:
    """What tells this pressing from the others, such as "Reissue, Remastered, Red vinyl"."""
    return joined([*(one for one in descriptions if one.lower() in EDITIONS), *more])


def tracks_of(tracks: list[dict]) -> str:
    lines = []
    for track in tracks:
        for one in (track, *(track.get("sub_tracks") or [])):
            length = f" ({one['duration']})" if one.get("duration") else ""
            lines.append(f"{one.get('position') or ''}. {one.get('title') or ''}{length}".lstrip(". "))
    return "\n".join(lines)


def condition(grade: str) -> str:
    grade = grade.lower()
    return next((value for value, words in GRADES if any(word in grade for word in words)), "")


def notes_of(notes: str, sleeve: str) -> str:
    return "\n".join(filter(None, (notes, f"Sleeve: {sleeve}" if sleeve else "")))


def music_format(value: str) -> str:
    value = value.lower()
    names = [('7" single', '7"'), ("LP", "lp"), ("LP", '12"'), ("LP", '10"'), ("LP", "vinyl"), ("CD", "cd")]
    names += [("Cassette", "cass"), ("Digital", "file"), ("Digital", "digital")]
    return next((name for name, word in names if word in value), "")
