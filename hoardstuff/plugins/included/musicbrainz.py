import re
from urllib.parse import quote

from django.utils.translation import gettext_lazy as _

from hoardstuff.plugins import (
    PAGE,
    Candidate,
    Member,
    Plugin,
    Spine,
    WholeSeries,
    Words,
    fetch,
    joined,
    plain_name,
    read_json,
    terms,
    year,
)

# By the MetaBrainz Foundation, https://github.com/metabrainz/metabrainz-logos, CC BY-SA 4.0. Only made to fit.
ICON = (("M11.6.8 2 6.4v11.2l9.6 5.6z", "#ba478f"), ("M12.4.8 22 6.4v11.2l-9.6 5.6z", "#eb743b"))


class MusicBrainz(Plugin):
    key, name, kinds = "musicbrainz", "MusicBrainz", ("music",)
    about = _("Albums by barcode, title and artist, with their tracks.")
    rank = 10
    icon = ICON
    VARIOUS = "89ad4ac3-39f7-470e-963a-56509c546377"  # "Various Artists", who aren't one
    TRIED, MOST_ALBUMS = 3, 500
    ADDRESS = "https://musicbrainz.org/ws/2/release"

    @classmethod
    def by_identifier(cls, barcode: str, kind: str = "") -> list[Candidate]:
        # A UPC is sometimes entered there with the leading zero of its EAN form.
        either = f"barcode:{barcode} OR barcode:0{barcode}" if len(barcode) == 12 else f"barcode:{barcode}"
        found = cls._ask(either, barcode)
        # A download can share the barcode of the disc, but only the disc was scanned.
        return sorted(found, key=lambda c: c.data["format"] == "Digital")

    @classmethod
    def search(cls, words: Words, kind: str = "", page: int = 1) -> list[Candidate]:
        anywhere = [
            f"(release:{word} OR artist:{word} OR label:{word} OR catno:{word})" for word in cls._terms(words.text)
        ]
        asked = {"release": words.title, "artist": words.maker, "label": words.publisher}
        named = [f"{field}:{word}" for field, text in asked.items() for word in cls._terms(text)]
        year = [f"date:{words.year}*"] if words.year else []
        if not (every := [*anywhere, *named, *year]):
            return []
        # With a word it doesn't know, whatever matches the others best is still worth seeing.
        query = " AND ".join(every) if cls._ask(" AND ".join(every)) else " OR ".join(every)
        return cls._ask(query, page=page)

    @staticmethod
    def _terms(text: str) -> list[str]:
        """Each word, quoted so that none of it is taken for the search language."""
        return [f'"{word}"' for word in terms(text)]

    @classmethod
    def _ask(cls, query: str, barcode: str = "", page: int = 1) -> list[Candidate]:
        params = {"query": query, "limit": PAGE, "offset": (page - 1) * PAGE, "fmt": "json"}
        body = fetch(cls.name, cls.ADDRESS, params, pace=1)
        return [cls._release(r, barcode) for r in read_json(cls.name, body).get("releases", [])]

    @classmethod
    def by_id(cls, source_id: str, kind: str) -> Candidate | None:
        release = cls._one(source_id)
        return cls._release(release) if release else None

    @classmethod
    def _one(cls, source_id: str) -> dict:
        params = {"inc": "artist-credits+labels+recordings", "fmt": "json"}
        return read_json(cls.name, fetch(cls.name, f"{cls.ADDRESS}/{quote(source_id)}", params, pace=1))

    @classmethod
    def everything_of(cls, maker: str, things: list[Candidate], kind: str) -> WholeSeries | None:
        name = re.sub(r"\s+\(\d+\)$", "", maker)  # Discogs calls the second of a name "Nirvana (2)"
        for artist in cls._artists(name, things)[: cls.TRIED]:
            whole = WholeSeries(maker, cls._albums(artist), source_url=f"https://musicbrainz.org/artist/{artist}")
            whole.kind, whole.by = kind, "maker"
            if whole.matches(things):  # and not someone else of that name
                return whole
        return None

    @classmethod
    def _artists(cls, name: str, things: list[Candidate]) -> list[str]:
        """The numbers of the artists of this name, those of things from there first."""
        found = []
        for thing in things:
            if thing.source == cls.key and not found:
                named = cls._one(thing.source_id).get("artist-credit") or []
                credits = [credit.get("artist") or {} for credit in named]
                found += [one["id"] for one in credits if plain_name(one.get("name", "")) == plain_name(name)]
        if not found and (words := cls._terms(name)):
            asked = {"query": " AND ".join(f"artist:{word}" for word in words), "limit": 10, "fmt": "json"}
            body = fetch(cls.name, "https://musicbrainz.org/ws/2/artist", asked, pace=1)
            known = read_json(cls.name, body).get("artists") or []
            found = [one["id"] for one in known if plain_name(one.get("name", "")) == plain_name(name)]
        return [one for one in found if one != cls.VARIOUS]

    @classmethod
    def _albums(cls, artist: str) -> list[Member]:
        """Each album once, however often it was released. Live albums, collections and EPs stand beside them."""
        members, start = [], 0
        while start < cls.MOST_ALBUMS:
            asked = {
                "artist": artist, "type": "album|ep", "release-group-status": "website-default", "limit": 100,
                "offset": start, "fmt": "json",
            }  # fmt: skip
            answer = read_json(cls.name, fetch(cls.name, "https://musicbrainz.org/ws/2/release-group", asked, pace=1))
            albums = answer.get("release-groups") or []
            for album in albums:
                more = [album.get("primary-type") or "", *(album.get("secondary-types") or [])]
                plain = more == ["Album"]
                members.append(
                    Member(
                        album["title"], album["id"], date=album.get("first-release-date") or "", beside=not plain,
                        cover_url=f"https://coverartarchive.org/release-group/{album['id']}/front-250",
                        source_url=f"https://musicbrainz.org/release-group/{album['id']}",
                        part="" if plain else ", ".join(more[1:] or more),
                    )
                )  # fmt: skip
            start += 100
            if not albums or start >= (answer.get("release-group-count") or 0):
                break
        return members

    @classmethod
    def _release(cls, release: dict, barcode: str = "") -> Candidate:
        media = release.get("media") or []
        labels = release.get("label-info") or []
        artist = "".join(
            (c.get("name") or c.get("artist", {}).get("name", "")) + (c.get("joinphrase") or "")
            for c in release.get("artist-credit") or []
        )
        return Candidate(
            title=release.get("title", ""),
            maker=artist,
            year=year(release.get("date")),
            identifier=barcode or release.get("barcode") or "",
            amazon=release.get("asin") or "",
            data={
                "format": cls._format(media[0].get("format") if media else ""),
                "label": joined((entry.get("label") or {}).get("name") for entry in labels),
                "catalogue_number": joined((entry.get("catalog-number") for entry in labels), 2),
                "country": release.get("country", ""),
                "discs": len(media) or None,
                "tracks": cls._tracks(media),
            },
            cover_url=f"https://coverartarchive.org/release/{release['id']}/front-500",
            cover_full=f"https://coverartarchive.org/release/{release['id']}/front-1200",
            source=cls.key,
            source_id=release["id"],
            source_url=f"https://musicbrainz.org/release/{release['id']}",
            exact=bool(barcode),
        )

    @staticmethod
    def _format(medium: str | None) -> str:
        medium = medium or ""
        if "7" in medium and "Vinyl" in medium:
            return '7" single'
        for word, ours in (("Vinyl", "LP"), ("CD", "CD"), ("Cassette", "Cassette"), ("Digital", "Digital")):
            if word in medium:
                return ours
        return ""

    @staticmethod
    def _tracks(media: list[dict]) -> str:
        lines = []
        for medium in media:
            for track in medium.get("tracks") or []:
                seconds = round((track.get("length") or 0) / 1000)
                length = f" ({seconds // 60}:{seconds % 60:02})" if seconds else ""
                lines.append(f"{track.get('number', '')}. {track.get('title', '')}{length}".lstrip(". "))
        return "\n".join(lines)

    @classmethod
    def enrich(cls, found: Candidate) -> Candidate:
        """Adds the track list and Amazon's number, which search results can leave out."""
        if release := cls._one(found.source_id):
            found.data["tracks"] = cls._tracks(release.get("media") or [])
            found.amazon = release.get("asin") or found.amazon
        return found

    # The paper in the back of a CD case is 151 by 118 mm, and its two edges, 6.5 mm each, are the spines.
    CD_BACK, CD_EDGE = 151 / 118, 6.5 / 151 * 100

    @classmethod
    def spine(cls, source_id: str) -> Spine | None:
        """People scan a spine by itself, or as the edge of the back of a CD."""
        # Where https://coverartarchive.org/release/…/ sends us, but over http.
        where = f"https://archive.org/download/mbid-{quote(source_id)}/index.json"
        images = read_json("Cover Art Archive", fetch("Cover Art Archive", where, pace=1)).get("images", [])
        shown = {frozenset(image.get("types") or ()): image for image in reversed(images)}
        for types, more in (({"Spine"}, {}), ({"Back", "Spine"}, {"edge": cls.CD_EDGE, "whole": cls.CD_BACK})):
            if image := shown.get(frozenset(types)):
                address = (image.get("thumbnails") or {}).get("1200") or image["image"]
                return Spine(address.replace("http://", "https://", 1), **more)
        return None
