import re
from datetime import date

from hoardstuff.plugins import (
    PAGE,
    Candidate,
    LookupKey,
    Member,
    Plugin,
    SourceError,
    WholeSeries,
    Words,
    fetch,
    joined,
    plain_name,
    read_json,
    several,
    year,
)
from hoardstuff.plugins import gettext_lazy as _


class Tmdb(Plugin):
    key, name, kinds = "tmdb", "TMDB", ("screen",)
    about = _("Films and series, with posters, cast and running times.")
    rank = 10
    lookup_key = LookupKey(
        _("Posters, cast and running times for films and TV."),
        "https://raetha.github.io/hoardstuff/guide/keys.html#tmdb",
    )

    @classmethod
    def _get(cls, path: str, **params) -> dict:
        key = cls.lookup_login()[1]
        # TMDB gives out a short key and a long token; either works here.
        headers = {"Authorization": f"Bearer {key}"} if len(key) > 40 else {}
        if not headers:
            params["api_key"] = key
        return read_json(cls.name, fetch(cls.name, f"https://api.themoviedb.org/3/{path}", params, headers))

    @classmethod
    def search(cls, words: Words, kind: str = "", page: int = 1) -> list[Candidate]:
        title = words.title or words.text
        if words.maker:
            found = cls._made_by(words.maker, title)
        elif title:
            found = cls._get("search/multi", query=title, page=(page + 1) // 2).get("results", [])
            people = [r for r in found if r.get("media_type") == "person"]
            named = [r for r in people if (r.get("name") or "").lower() == title.lower()]
            if named or len(people) == len(found) > 0:
                # A name was typed, so what that person made is what they are after.
                found = cls._credits((named or people)[0]["id"])
            else:
                # Each of its pages holds two of ours.
                found = found[PAGE:] if page % 2 == 0 else found[:PAGE]
                # It puts what is talked about now first, also before what is called just that.
                made = cls._candidates(found, words.year)
                return sorted(made, key=lambda one: one.title.casefold() != title.strip().casefold())
        else:
            return []
        return cls._candidates(found, words.year)[(page - 1) * PAGE : page * PAGE]

    @classmethod
    def _made_by(cls, name: str, title: str) -> list[dict]:
        people = cls._get("search/person", query=name).get("results", [])
        wanted = title.lower()
        found = cls._credits(people[0]["id"]) if people else []
        return [r for r in found if wanted in (r.get("title") or r.get("name") or "").lower()]

    @classmethod
    def _credits(cls, person: int) -> list[dict]:
        """What someone directed, created or acted in, best known first."""
        answer = cls._get(f"person/{int(person)}/combined_credits")
        made = [r for r in answer.get("crew", []) if r.get("job") in ("Director", "Creator")]
        by_id = {(r.get("media_type"), r["id"]): r for r in (*answer.get("cast", []), *made)}
        return sorted(by_id.values(), key=lambda r: -(r.get("vote_count") or 0))

    @classmethod
    def _candidates(cls, found: list[dict], year: int | None) -> list[Candidate]:
        made = [cls._title(r, f"{r['media_type']}/{r['id']}") for r in found if r.get("media_type") in ("movie", "tv")]
        return [c for c in made if not year or c.year == year]

    @classmethod
    def by_id(cls, source_id: str, kind: str) -> Candidate | None:
        if not cls.ready():
            raise SourceError(f"{cls.name} needs a key.")
        info = cls._one(source_id)
        if not info.get("id"):
            return None
        found = cls._title(info, source_id)
        found.show = False
        return found

    @classmethod
    def _one(cls, source_id: str) -> dict:
        return cls._get(source_id.partition("@")[0], append_to_response="credits")

    @classmethod
    def seasons(cls, show: Candidate) -> dict[int, int | None]:
        return {number: year(season.get("air_date")) for number, season in cls._aired(cls._one(show.source_id)).items()}

    @staticmethod
    def _aired(info: dict) -> dict[int, dict]:
        """The seasons that came out, by number. It also lists ones that are only announced."""
        today = date.today().isoformat()
        known = {season["season_number"]: season for season in info.get("seasons") or [] if "season_number" in season}
        return {
            number: known[number] for number in sorted(known) if "" < (known[number].get("air_date") or "") <= today
        }

    @classmethod
    def _title(cls, info: dict, source_id: str) -> Candidate:
        poster = info.get("poster_path")
        return Candidate(
            title=info.get("title") or info.get("name", ""),
            year=year(info.get("release_date") or info.get("first_air_date")),
            data={"summary": info.get("overview", "")},
            cover_url=f"https://image.tmdb.org/t/p/w500{poster}" if poster else "",
            cover_full=f"https://image.tmdb.org/t/p/original{poster}" if poster else "",
            source=cls.key,
            source_id=source_id,
            source_url=f"https://www.themoviedb.org/{source_id.replace('@', '/season/')}",
            show=source_id.startswith("tv/"),
        )

    @classmethod
    def enrich(cls, found: Candidate) -> Candidate:
        info = cls._one(found.source_id)
        found.series = cls._series_name(info.get("belongs_to_collection") or {})
        aired, (_, _, season) = cls._aired(info), found.source_id.partition("@")
        if numbered := [number for number in aired if number]:
            found.data["season_count"] = max(numbered)
        if season.isdecimal() and (one := aired.get(int(season))):
            found.year = year(one["air_date"])
            found.source_url = f"https://www.themoviedb.org/{found.source_id.replace('@', '/season/')}"
            if poster := one.get("poster_path"):
                found.cover_url = f"https://image.tmdb.org/t/p/w500{poster}"
                found.cover_full = f"https://image.tmdb.org/t/p/original{poster}"
        credits = info.get("credits", {})
        directors = [p["name"] for p in credits.get("crew", []) if p.get("job") == "Director"]
        found.maker = joined(directors or (p.get("name") for p in info.get("created_by", [])))
        found.data |= {
            "runtime": info.get("runtime"),
            "genre": several(g.get("name") for g in info.get("genres", [])),
            "cast": several(p.get("name") for p in credits.get("cast", [])),
            "studio": joined((c.get("name") for c in info.get("production_companies", [])), 2),
        }
        return found

    @staticmethod
    def _series_name(collection: dict) -> str:
        """TMDB says "Ghostbusters Collection". Here a collection is what someone owns."""
        return re.sub(r"\s+collection$", "", (collection.get("name") or "")[:300], flags=re.IGNORECASE)

    @classmethod
    def whole_series(cls, name: str, things: list[Candidate], kind: str) -> WholeSeries | None:
        for number in cls._collections(name, things):
            found = cls._get(f"collection/{number}")
            if found.get("parts"):
                return WholeSeries(
                    cls._series_name(found),
                    [cls._part(film) for film in found["parts"]],
                    source_id=str(number),
                    source_url=f"https://www.themoviedb.org/collection/{number}",
                )
        return None

    @classmethod
    def _collections(cls, name: str, things: list[Candidate]):
        """The numbers of what TMDB calls collections: the one its own films are in, or else one of this name."""
        for thing in things:
            if thing.source == cls.key and thing.source_id.startswith("movie/"):
                if number := (cls._one(thing.source_id).get("belongs_to_collection") or {}).get("id"):
                    yield int(number)
                    return
        for found in cls._get("search/collection", query=name).get("results", []):
            if plain_name(found.get("name") or "") == plain_name(name):
                yield int(found["id"])

    @classmethod
    def _part(cls, film: dict) -> Member:
        found = cls._title(film, f"movie/{film['id']}")
        return Member(
            found.title, found.source_id, date=film.get("release_date") or "",
            announced=not film.get("release_date"), cover_url=found.cover_url, source_url=found.source_url,
        )  # fmt: skip
