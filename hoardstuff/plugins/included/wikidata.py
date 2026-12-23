import re

from hoardstuff.plugins import (
    PAGE,
    Candidate,
    Plugin,
    Words,
    fetch,
    joined,
    on_platform,
    on_platforms,
    platform_name,
    read_json,
    several,
    terms,
    year,
)


class Wikidata(Plugin):
    """Films and games without a key. Facts only: the pictures it links are rarely covers."""

    key, name, kinds = "wikidata", "Wikidata", ("screen", "boardgames", "videogames")
    about = "Films and games, without a key and without pictures."
    rank = 90  # last, since it has no covers
    ADDRESS = "https://www.wikidata.org/w/api.php"
    GAME_MAKERS = ("P287", "P50", "P170", "P178")  # designed by, author, creator, developer
    KINDS = {
        "screen": ["Q11424", "Q5398426", "Q24869", "Q202866", "Q29168811", "Q1259759"],
        "boardgames": ["Q131436", "Q142714", "Q1191150"],
        # Video games, their expansions, compilations, remakes and remasters.
        "videogames": ["Q7889", "Q209163", "Q16070115", "Q4393107", "Q65963104"],
    }
    # Who a search for a maker looks for: by which statements, and whether only among people.
    MAKERS = {
        "screen": (("P57", "P161"), ["P31=Q5"]),
        "boardgames": (GAME_MAKERS, ["P31=Q5"]),
        "videogames": (("P178",), []),
    }

    @classmethod
    def _get(cls, **params) -> dict:
        return read_json(cls.name, fetch(cls.name, cls.ADDRESS, {"format": "json", **params}))

    @classmethod
    def _find(cls, text: str, *having: str, limit: int = PAGE, page: int = 1) -> list[str]:
        """The things described by these words that have one of each group of statements."""
        asked = " ".join([*terms(text), *(f"haswbstatement:{group}" for group in having)])
        hits = cls._get(
            action="query", list="search", srsearch=asked, srlimit=limit, sroffset=(page - 1) * limit, srnamespace=0
        )
        return [hit["title"] for hit in hits.get("query", {}).get("search", [])]

    @classmethod
    def _linked_to(cls, name: str, props: tuple, *having: str) -> str:
        """The statement group for "made by *name*", or nothing when nobody is called that."""
        who = cls._find(name, *having, limit=3)
        return "|".join(f"{prop}={q}" for prop in props for q in who)

    @classmethod
    def search(cls, words: Words, kind: str, page: int = 1) -> list[Candidate]:
        only = "|".join(f"P31={q}" for q in cls.KINDS[kind])
        makers, who = cls.MAKERS[kind]
        having = [only]
        for name, props, people in ((words.maker, makers, who), (words.publisher, ("P123",), [])):
            if name:
                if not (group := cls._linked_to(name, props, *people)):
                    return []
                having.append(group)
        # Descriptions hold the year, as in "1995 film by Michael Mann".
        text = " ".join(str(part) for part in (words.text, words.title, words.year) if part)
        ids = cls._find(text, *having, page=page)
        if not ids and words.text and (group := cls._linked_to(words.text, makers, *who)):
            ids = cls._find("", only, group, page=page)
        return cls._made(ids, kind) if ids else []

    @classmethod
    def by_id(cls, source_id: str, kind: str) -> Candidate | None:
        number, _, part = source_id.partition("@")
        found = next(iter(cls._made([number], kind)), None)
        if kind != "screen":
            return on_platform(found, part)
        if found:
            found.source_id, found.show = source_id, False
        return found

    def seasons(self, show: Candidate) -> dict[int, int | None]:
        """It says how many there are, and nothing about each."""
        return dict.fromkeys(range(1, int(show.data.get("season_count") or 0) + 1))

    @classmethod
    def _made(cls, ids: list[str], kind: str) -> list[Candidate]:
        entities = cls._entities(ids, "labels|claims")
        linked = {
            q
            for entity in entities.values()
            for prop in (
                "P57",
                "P161",
                "P136",
                "P272",
                *cls.GAME_MAKERS,
                "P123",
                "P179",
                "P400",
                "P404",
                "P852",
                "P908",
            )
            for q in cls._ids(entity, prop)[: 20 if prop == "P400" else 6]
        }
        names = {}
        for start in range(0, len(linked), 50):
            for q, entity in cls._entities(sorted(linked)[start : start + 50], "labels").items():
                names[q] = cls._label(entity)
        make = {"screen": cls._film, "boardgames": cls._game, "videogames": cls._video_game}[kind]
        return [make(entities[q], names) for q in ids if q in entities and cls._label(entities[q])]

    @classmethod
    def _entities(cls, ids: list[str], props: str) -> dict:
        answer = cls._get(action="wbgetentities", ids="|".join(ids), props=props, languages="en|mul")
        return {q: e for q, e in answer.get("entities", {}).items() if "missing" not in e}

    @staticmethod
    def _label(entity: dict) -> str:
        labels = entity.get("labels", {})
        return (labels.get("en") or labels.get("mul") or {}).get("value", "")

    @staticmethod
    def _claims(entity: dict, prop: str) -> list[dict]:
        """The statements about it, leaving out the ones marked as wrong or unknown."""
        return [
            claim
            for claim in entity.get("claims", {}).get(prop, [])
            if claim.get("rank") != "deprecated" and "datavalue" in claim.get("mainsnak", {})
        ]

    @classmethod
    def _values(cls, entity: dict, prop: str) -> list:
        return [claim["mainsnak"]["datavalue"]["value"] for claim in cls._claims(entity, prop)]

    @classmethod
    def _ids(cls, entity: dict, prop: str) -> list[str]:
        return [v["id"] for v in cls._values(entity, prop) if isinstance(v, dict) and "id" in v]

    @classmethod
    def _amount(cls, entity: dict, prop: str) -> int | None:
        amounts = [v["amount"] for v in cls._values(entity, prop) if isinstance(v, dict) and "amount" in v]
        return round(float(amounts[0])) if amounts else None

    @classmethod
    def _first_year(cls, entity: dict) -> int | None:
        years = [year(v["time"]) for v in cls._values(entity, "P577") if isinstance(v, dict) and "time" in v]
        return min((y for y in years if y), default=None)

    @classmethod
    def _base(cls, entity: dict, names: dict, maker: str, data: dict) -> Candidate:
        # The first series it is part of, and its number there.
        claim = next(iter(cls._claims(entity, "P179")), {})
        series = claim.get("mainsnak", {}).get("datavalue", {}).get("value", {}).get("id")
        number = next(iter(claim.get("qualifiers", {}).get("P1545", [])), {})
        return Candidate(
            series=names.get(series, ""),
            series_number=str(number.get("datavalue", {}).get("value", "")),
            title=cls._label(entity),
            maker=maker,
            year=cls._first_year(entity),
            data=data,
            source=cls.key,
            source_id=entity["id"],
            source_url=f"https://www.wikidata.org/wiki/{entity['id']}",
        )

    @classmethod
    def _film(cls, entity: dict, names: dict) -> Candidate:
        def named(prop: str, limit: int) -> str:
            return joined((names.get(q) for q in cls._ids(entity, prop)[:6]), limit)

        data = {
            "runtime": cls._amount(entity, "P2047"),
            "cast": several(names.get(q) for q in cls._ids(entity, "P161")[:6]),
            "genre": several(names.get(q) for q in cls._ids(entity, "P136")[:6]),
            "studio": named("P272", 2),
        }
        found = cls._base(entity, names, named("P57", 3), data)
        if "Q5398426" in cls._ids(entity, "P31"):  # a television series
            found.show, found.data["season_count"] = True, cls._amount(entity, "P2437")
        return found

    @classmethod
    def _game(cls, entity: dict, names: dict) -> Candidate:
        def named(prop: str, limit: int) -> str:
            return joined((names.get(q) for q in cls._ids(entity, prop)[:6]), limit)

        data = {
            "min_players": cls._amount(entity, "P1872"),
            "max_players": cls._amount(entity, "P1873"),
            "minutes": cls._amount(entity, "P2047"),
            "min_age": cls._amount(entity, "P2899"),
            "publisher": named("P123", 1),
        }
        maker = next((n for p in cls.GAME_MAKERS if (n := named(p, 4))), "")
        return cls._base(entity, names, maker, data)

    @classmethod
    def _video_game(cls, entity: dict, names: dict) -> Candidate:
        def named(*props: str) -> list[str]:
            return several(names.get(q) for prop in props for q in cls._ids(entity, prop)[:6])

        data = {
            "publisher": joined(named("P123"), 2),
            "genre": named("P136"),
            "modes": [re.sub(r" (video game|mode)$", "", mode).capitalize() for mode in named("P404")],
            "max_players": cls._amount(entity, "P1873"),
            "age_rating": joined([*(f"ESRB {rating}" for rating in named("P852")), *named("P908")]),
        }
        found = cls._base(entity, names, joined(named("P178"), 3), data)
        years = {ours: None for q in cls._ids(entity, "P400") if (ours := platform_name(names.get(q) or ""))}
        for claim in cls._claims(entity, "P577"):
            when = year(claim["mainsnak"]["datavalue"]["value"].get("time"))
            for on in claim.get("qualifiers", {}).get("P400", []):
                ours = platform_name(names.get(on.get("datavalue", {}).get("value", {}).get("id")) or "")
                if when and ours in years:
                    years[ours] = min(when, years[ours] or when)
        return on_platforms(found, years)
