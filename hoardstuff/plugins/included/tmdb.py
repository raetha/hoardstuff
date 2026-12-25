import re
from datetime import date

from django.utils.translation import gettext_lazy as _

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

ICON = (  # from Simple Icons, CC0
    "M6.62 12a2.291 2.291 0 0 1 2.292-2.295h-.013A2.291 2.291 0 0 1 11.189 12a2.291 2.291 0 0 1-2.29 2.291h.013A2.2"
    "91 2.291 0 0 1 6.62 12zm10.72-4.062h4.266a2.291 2.291 0 0 0 2.29-2.291 2.291 2.291 0 0 0-2.29-2.296H17.34a2.29"
    "1 2.291 0 0 0-2.291 2.296 2.291 2.291 0 0 0 2.29 2.29zM2.688 20.645h8.285a2.291 2.291 0 0 0 2.291-2.292 2.291 "
    "2.291 0 0 0-2.29-2.295H2.687a2.291 2.291 0 0 0-2.291 2.295 2.291 2.291 0 0 0 2.29 2.292zm10.881-6.354h.81l1.89"
    "4-4.586H15.19l-1.154 3.008h-.013l-1.135-3.008h-1.154zm4.208 0h1.011V9.705h-1.011zm2.878 0h3.235v-.93h-2.223v-."
    "933h1.99v-.934h-1.99v-.855h2.107v-.934h-3.112zM1.31 7.941h1.01V4.247h1.31v-.895H0v.895h1.31zm3.747 0h1.011V5.9"
    "59h1.958v1.984h1.011v-4.59h-1.01v1.711H6.061V3.351H5.057zm5.348 0h3.242v-.933H11.41v-.934h1.99v-.933h-1.99v-.8"
    "56h2.107v-.934h-3.112zM.162 14.296h1.005v-3.52h.013l1.167 3.52h.765l1.206-3.52h.013v3.52h1.011v-4.59H3.82L2.75"
    "5 12.7h-.013L1.686 9.705H.156zm14.534 6.353h1.641a3.188 3.188 0 0 0 .98-.149 2.531 2.531 0 0 0 .824-.437 2.123"
    " 2.123 0 0 0 .567-.713 2.193 2.193 0 0 0 .223-.983 2.399 2.399 0 0 0-.218-1.07 1.958 1.958 0 0 0-.586-.716 2.4"
    "05 2.405 0 0 0-.873-.392 4.349 4.349 0 0 0-1.046-.13h-1.519zm1.013-3.656h.596a2.26 2.26 0 0 1 .606.08 1.514 1."
    "514 0 0 1 .503.244 1.167 1.167 0 0 1 .34.412 1.28 1.28 0 0 1 .13.587 1.546 1.546 0 0 1-.13.658 1.127 1.127 0 0"
    " 1-.347.433 1.41 1.41 0 0 1-.518.238 2.797 2.797 0 0 1-.649.07h-.538zm4.686 3.656h1.88a2.997 2.997 0 0 0 .613-"
    ".064 1.735 1.735 0 0 0 .554-.214 1.221 1.221 0 0 0 .402-.39 1.105 1.105 0 0 0 .155-.606 1.188 1.188 0 0 0-.071"
    "-.415 1.01 1.01 0 0 0-.204-.34 1.087 1.087 0 0 0-.317-.24 1.297 1.297 0 0 0-.413-.13v-.012a1.203 1.203 0 0 0 ."
    "575-.366.962.962 0 0 0 .216-.648 1.081 1.081 0 0 0-.149-.603 1.022 1.022 0 0 0-.389-.354 1.673 1.673 0 0 0-.54"
    "-.169 4.463 4.463 0 0 0-.6-.041h-1.712zm1.011-3.734h.687a1.4 1.4 0 0 1 .24.022.748.748 0 0 1 .22.075.432.432 0"
    " 0 1 .16.147.418.418 0 0 1 .061.236.47.47 0 0 1-.055.233.433.433 0 0 1-.146.156.62.62 0 0 1-.204.084 1.058 1.0"
    "58 0 0 1-.23.026h-.745zm0 1.835h.765a1.96 1.96 0 0 1 .266.02 1.015 1.015 0 0 1 .26.07.519.519 0 0 1 .204.152.4"
    "06.406 0 0 1 .08.26.481.481 0 0 1-.06.253.519.519 0 0 1-.16.168.62.62 0 0 1-.217.09 1.155 1.155 0 0 1-.237.027"
    "H21.4z"
)


class Tmdb(Plugin):
    key, name, kinds = "tmdb", "TMDB", ("screen",)
    about = _("Films and series, with posters, cast and running times.")
    rank = 10
    icon = ICON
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
