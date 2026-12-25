import re

from django.utils.translation import gettext_lazy as _

from hoardstuff.inventory import seasons
from hoardstuff.plugins import (
    PAGE,
    Candidate,
    Member,
    Plugin,
    WholeSeries,
    Words,
    fetch,
    joined,
    on_platform,
    on_platforms,
    plain_name,
    platform_name,
    read_json,
    several,
    terms,
    year,
)

ICON = (  # from Simple Icons, CC0
    "M0 4.583v14.833h.865V4.583zm1.788 0v14.833h2.653V4.583zm3.518 0v14.832H7.96V4.583zm3.547 0v14.834h.866V4.583"
    "zm1.789 0v14.833h.865V4.583zm1.759 0v14.834h2.653V4.583zm3.518 0v14.834h.923V4.583zm1.788 0v14.833h2.653V4.5"
    "83zm3.64 0v14.834h.865V4.583zm1.788 0v14.834H24V4.583Z"
)


class Wikidata(Plugin):
    """Films and games without a key. Facts only: the pictures it links are rarely covers."""

    key, name, kinds = "wikidata", "Wikidata", ("screen", "boardgames", "videogames")
    about = _("Films and games, without pictures, and which books belong to a series.")
    rank = 90  # last, since it has no covers
    icon = ICON
    ADDRESS = "https://www.wikidata.org/w/api.php"
    EXTENDS = "P8646"  # expansion of
    GAME_MAKERS = ("P287", "P50", "P170", "P178")  # designed by, author, creator, developer
    KINDS = {
        "screen": ["Q11424", "Q5398426", "Q24869", "Q202866", "Q29168811", "Q1259759"],
        # Tabletop games, such as Carcassonne, and games with cards of their own, such as Dominion, are filed apart.
        "boardgames": ["Q131436", "Q142714", "Q1191150", "Q3244175", "Q3177859"],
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
        number, _mark, part = source_id.partition("@")
        found = next(iter(cls._made([number], kind)), None)
        if kind != "screen":
            return on_platform(found, part)
        if found:
            found.source_id, found.show = source_id, False
        return found

    def seasons(self, show: Candidate) -> dict[int, int | None]:
        """It says how many there are, and nothing about each."""
        return dict.fromkeys(range(1, seasons.count(show.data) + 1))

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
                cls.EXTENDS,
            )
            for q in cls._ids(entity, prop)[: 20 if prop == "P400" else 6]
        }
        names = cls._names(linked)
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
            extends=[{"title": names[q], "source_id": q} for q in cls._ids(entity, cls.EXTENDS)[:6] if names.get(q)],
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

    # ---- what was made for a game

    @classmethod
    def additions(cls, thing: Candidate, kind: str) -> WholeSeries | None:
        if kind not in ("boardgames", "videogames"):
            return None
        game = thing.source_id.partition("@")[0] if thing.source == cls.key else cls._number_of(thing, kind)
        ids = cls._find("", f"{cls.EXTENDS}={game}", limit=50) if game else []
        if not ids:
            return None
        found = [entity for entity in cls._entities(ids, "labels|claims").values() if cls._label(entity)]
        names = cls._names({q for entity in found for q in cls._made_by(entity, kind)})
        members = [cls._member(entity, "", kind, names) for entity in found]
        return WholeSeries(thing.title, members, source_id=game, source_url=f"https://www.wikidata.org/wiki/{game}")

    @classmethod
    def _number_of(cls, thing: Candidate, kind: str) -> str:
        """The game of this name and year there, for one that came from another source."""
        ids = cls._find(thing.title, "|".join(f"P31={q}" for q in cls.KINDS[kind]), limit=PAGE)
        # Its expansions point to it as well, also when it is filed there as another kind of game.
        more = cls._find(thing.title, cls.EXTENDS, limit=PAGE)
        for one in (cls._entities(more, "claims") if more else {}).values():
            ids += cls._ids(one, cls.EXTENDS)
        ids = list(dict.fromkeys(ids))[:50]
        for number, entity in (cls._entities(ids, "labels|aliases|claims") if ids else {}).items():
            came_out = cls._first_year(entity)
            near = thing.year and came_out and abs(came_out - thing.year) <= 1
            called = [cls._label(entity), *(a["value"] for a in entity.get("aliases", {}).get("en", []))]
            if near and plain_name(thing.title) in map(plain_name, called):
                return number
        return ""

    # ---- what is in a series

    series_kinds = (*kinds, "books")  # it has no editions of books, but it does know which ones belong together
    # What counts as one thing: works, not their editions, chapters or episodes. Novels are literary works there.
    WORKS = {**KINDS, "books": ["Q7725634", "Q47461344", "Q8261", "Q571", "Q149537"]}
    IN_SERIES = ("P179", "P8345")  # part of the series; many films only name their media franchise
    TRIED = 4  # series of one name
    MANY = 200  # things in one series that are asked for

    @classmethod
    def whole_series(cls, name: str, things: list[Candidate], kind: str) -> WholeSeries | None:
        # Several can go by the name, such as a series, the films made from it and the world they are set in.
        for series, called in cls._named_series(name, things, kind)[: cls.TRIED]:
            whole = cls._listed(series, called, kind)
            if len(whole.members) > 1 and whole.tidy().matches(things):
                return whole
        return None

    @classmethod
    def _listed(cls, series: str, called: str, kind: str) -> WholeSeries:
        works = "|".join(f"P31={q}" for q in cls.WORKS[kind])
        ids = cls._find("", "|".join(f"{prop}={series}" for prop in cls.IN_SERIES), works, limit=cls.MANY)
        found = {}
        for start in range(0, len(ids), 50):
            found |= cls._entities(ids[start : start + 50], "labels|claims")
        makers = {q for entity in found.values() for q in cls._made_by(entity, kind)}
        names = cls._names(makers)
        members = [cls._member(entity, series, kind, names) for entity in found.values() if cls._label(entity)]
        address = f"https://www.wikidata.org/wiki/{series}"
        return WholeSeries(called, members, source=cls.key, source_id=series, source_url=address)

    @classmethod
    def _named_series(cls, name: str, things: list[Candidate], kind: str) -> list[tuple[str, str]]:
        """The series of this name that the things may be in there, the likeliest first."""
        found = {}
        for thing in things:
            if thing.source == cls.key:
                ids = [thing.source_id.partition("@")[0]]
            else:
                ids = cls._find(thing.title, "|".join(f"P31={q}" for q in cls.WORKS[kind]), limit=5)
            works = cls._entities(ids, "claims").values() if ids else ()
            series = [q for prop in cls.IN_SERIES for work in works for q in cls._ids(work, prop)]
            names = cls._names(set(series))
            found |= {q: names[q] for q in series if plain_name(names.get(q, "")) == plain_name(name)}
            if found:
                break
        return list(found.items())

    @classmethod
    def _names(cls, ids) -> dict[str, str]:
        names, ids = {}, sorted(ids)
        for start in range(0, len(ids), 50):
            names |= {q: cls._label(e) for q, e in cls._entities(ids[start : start + 50], "labels").items()}
        return names

    @classmethod
    def _made_by(cls, entity: dict, kind: str) -> list[str]:
        """Who made it, by the first statement that says so."""
        props = {"screen": ("P57",), "books": ("P50",), "videogames": ("P178",)}.get(kind, cls.GAME_MAKERS)
        return next((ids for prop in props if (ids := cls._ids(entity, prop)[:6])), [])

    @classmethod
    def _member(cls, entity: dict, series: str, kind: str, names: dict) -> Member:
        parts = (c for c in cls._claims(entity, "P179") if c["mainsnak"]["datavalue"]["value"].get("id") == series)
        claim = next(parts, {})  # a franchise doesn't number what is in it
        number = next(iter(claim.get("qualifiers", {}).get("P1545", [])), {})
        came_out = cls._first_year(entity)
        return Member(
            cls._label(entity), entity["id"], str(number.get("datavalue", {}).get("value", "")),
            maker=joined(names.get(q) for q in cls._made_by(entity, kind)), date=str(came_out or ""),
            source_url=f"https://www.wikidata.org/wiki/{entity['id']}",
        )  # fmt: skip
