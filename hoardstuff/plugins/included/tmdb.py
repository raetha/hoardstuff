import re

from hoardstuff.plugins import (
    PAGE,
    Candidate,
    LookupKey,
    Plugin,
    SourceError,
    Words,
    fetch,
    joined,
    read_json,
    several,
    year,
)


class Tmdb(Plugin):
    key, name, kinds = "tmdb", "TMDB", ("screen",)
    about = "Films and series, with posters, cast and running times."
    rank = 10
    lookup_key = LookupKey(
        "Posters, cast and running times for films and TV.", "https://www.themoviedb.org/settings/api"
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
                return cls._candidates(found, words.year)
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
        return cls._title(info, source_id) if info.get("id") else None

    @classmethod
    def _one(cls, source_id: str) -> dict:
        return cls._get(source_id, append_to_response="credits")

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
            source_url=f"https://www.themoviedb.org/{source_id}",
        )

    @classmethod
    def enrich(cls, found: Candidate) -> Candidate:
        info = cls._one(found.source_id)
        # TMDB says "Ghostbusters Collection". Here a collection is what someone owns.
        found.series = re.sub(
            r"\s+collection$", "", (info.get("belongs_to_collection") or {}).get("name") or "", flags=re.IGNORECASE
        )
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
