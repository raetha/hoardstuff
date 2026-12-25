import html
import re
from xml.etree import ElementTree

from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from hoardstuff.plugins import (
    PAGE,
    Candidate,
    LookupKey,
    Member,
    Plugin,
    Record,
    SourceError,
    WholeSeries,
    Words,
    amount,
    day,
    fetch,
    filled,
    identifier,
    joined,
    plain,
    rating,
    read_rows,
    several,
    whole,
    year,
)  # fmt: skip

ICON = (  # from Simple Icons, CC0
    "m19.7 4.44-2.38.64L19.65 0 4.53 5.56l.83 6.67-1.4 1.34L8.12 24l8.85-3.26 3.07-7.22-1.32-1.27.98-7.81Z"
)


class BoardGameGeek(Plugin):
    key, name, kinds = "bgg", "BoardGameGeek", ("boardgames",)
    about = gettext_lazy("Your games, wish list, and what you paid.")
    rank = 10
    icon = ICON
    lookup_key = LookupKey(
        gettext_lazy("Box art, player counts and complexity for board games."),
        "https://raetha.github.io/hoardstuff/guide/keys.html#boardgamegeek",
    )
    file_help = gettext_lazy(
        "On your Collection page, signed in: Download board games. That includes your private notes and prices."
    )

    def recognises(self, file):
        return file.has("objectname", "objectid", "own")

    def read_file(self, file):
        return read_rows(self.key, file, record_of)

    # ---- looking games up

    @classmethod
    def _get(cls, path: str, **params) -> ElementTree.Element:
        headers = {"Authorization": f"Bearer {cls.lookup_login()[1]}"}
        body = fetch(cls.name, f"https://boardgamegeek.com/xmlapi2/{path}", params, headers, pace=1)
        # A document type could define entities that expand without end; these answers never have one.
        if b"<!DOCTYPE" in body[:1000] or b"<!ENTITY" in body:
            raise SourceError(_("%(name)s sent something that can't be read.") % {"name": cls.name})
        try:
            return ElementTree.fromstring(body or b"<items/>")
        except ElementTree.ParseError as exc:
            raise SourceError(_("%(name)s sent something that can't be read.") % {"name": cls.name}) from exc

    @classmethod
    def search(cls, words: Words, kind: str = "", page: int = 1) -> list[Candidate]:
        """By name and year only: it can't be asked who made a game."""
        text = words.title or words.text
        if not text or words.maker or words.publisher:
            return []
        hits = cls._get("search", query=text, type="boardgame,boardgameexpansion").findall("item")
        if words.year:
            hits = [i for i in hits if i.find("yearpublished") is not None]
            hits = [i for i in hits if i.find("yearpublished").get("value") == str(words.year)]
        wanted = text.lower()
        # Exact names first, then the shortest, which is rarely an expansion.
        hits.sort(key=lambda i: (cls._name(i).lower() != wanted, len(cls._name(i))))
        ids = list(dict.fromkeys(i.get("id", "") for i in hits))[(page - 1) * PAGE : page * PAGE]
        if not ids:
            return []
        games = {g.get("id"): cls._game(g) for g in cls._get("thing", id=",".join(ids), stats=1).findall("item")}
        return [games[i] for i in ids if i in games]

    @classmethod
    def by_id(cls, source_id: str, kind: str) -> Candidate | None:
        if not cls.ready():
            raise SourceError(_("%(name)s needs a token.") % {"name": cls.name})
        game = cls._get("thing", id=source_id, stats=1).find("item")
        return cls._game(game) if game is not None else None

    TO_A_REQUEST = 20  # things that it answers about at once
    MANY = 100  # expansions to ask more about than their name
    BESIDE = r"\b(promo|promos|promotional)\b"

    @classmethod
    def additions(cls, thing: Candidate, kind: str) -> WholeSeries | None:
        """A game names all its expansions. When each came out, and which ones fans made, takes more questions."""
        if thing.source != cls.key or not thing.source_id:
            return None
        game = cls._get("thing", id=thing.source_id, stats=1).find("item")
        if game is None:
            return None
        named = {one["source_id"]: one["title"] for one in cls._expansions(game, inbound=False)}
        ids, known = list(named), {}
        for start in range(0, min(len(ids), cls.MANY), cls.TO_A_REQUEST):
            asked = ids[start : min(start + cls.TO_A_REQUEST, cls.MANY)]
            known |= {one.get("id", ""): one for one in cls._get("thing", id=",".join(asked)).findall("item")}
        members = [cls._member(number, title, known.get(number)) for number, title in named.items()]
        address = f"https://boardgamegeek.com/boardgame/{thing.source_id}"
        return WholeSeries(cls._name(game) or thing.title, members, source_id=thing.source_id, source_url=address)

    @classmethod
    def _member(cls, number: str, title: str, item: ElementTree.Element | None) -> Member:
        out, fans = None, False
        if item is not None:
            node = item.find("yearpublished")
            out = year(node.get("value", "")) if node is not None else None
            fans = any(n.get("value") == "Fan Expansion" for n in item.findall("link"))
        beside = fans or bool(re.search(cls.BESIDE, title[:300], re.IGNORECASE))
        address = f"https://boardgamegeek.com/boardgameexpansion/{number}"
        return Member(title, number, date=str(out or ""), beside=beside, source_url=address)

    @staticmethod
    def _expansions(item: ElementTree.Element, *, inbound: bool) -> list[dict]:
        """What it is linked with as an expansion: the games it is for when *inbound*, or else what is for it."""
        links = [n for n in item.findall("link") if n.get("type") == "boardgameexpansion"]
        return [
            {"title": n.get("value", ""), "source_id": n.get("id", "")}
            for n in links
            if (n.get("inbound") == "true") == inbound and n.get("id", "").isdigit() and n.get("value")
        ]

    @staticmethod
    def _name(item: ElementTree.Element) -> str:
        names = item.findall("name")
        best = next((n for n in names if n.get("type") == "primary"), names[0] if names else None)
        return best.get("value", "") if best is not None else ""

    @classmethod
    def _game(cls, item: ElementTree.Element) -> Candidate:
        def value(tag: str) -> str:
            node = item.find(tag)
            return node.get("value", "") if node is not None else ""

        def whole(tag: str) -> int | None:
            return int(value(tag)) if value(tag).isdigit() and int(value(tag)) else None

        def links(kind: str, limit: int) -> str:
            return joined((n.get("value") for n in item.findall("link") if n.get("type") == kind), limit)

        weight = value("statistics/ratings/averageweight")
        return Candidate(
            title=cls._name(item),
            maker=links("boardgamedesigner", 4),
            year=year(value("yearpublished")),
            data={
                "format": "Expansion" if item.get("type") == "boardgameexpansion" else "Base game",
                "min_players": whole("minplayers"),
                "max_players": whole("maxplayers"),
                "minutes": whole("playingtime"),
                "min_age": whole("minage"),
                "complexity": f"{float(weight):.1f}" if re.fullmatch(r"[1-9][\d.]*", weight) else "",
                "publisher": links("boardgamepublisher", 1),
                "mechanics": several(
                    n.get("value") for n in item.findall("link") if n.get("type") == "boardgamemechanic"
                ),
                "summary": html.unescape(item.findtext("description") or "").strip(),
            },
            cover_url=item.findtext("image") or "",
            source=cls.key,
            source_id=item.get("id", ""),
            source_url=f"https://boardgamegeek.com/boardgame/{item.get('id', '')}",
            extends=cls._expansions(item, inbound=True),
        )


def record_of(row: dict, line: int) -> Record:
    lists = [
        ("own", "Owned"),
        ("preordered", "Preordered"),
        ("wishlist", "Wish list"),
        ("wanttobuy", "Want to buy"),
        ("want", "Want in trade"),
        ("wanttoplay", "Want to play"),
        ("prevowned", "Previously owned"),
    ]
    kinds = {"standalone": "Base game", "expansion": "Expansion", "accessory": "Accessory"}
    weight = rating(row.get("avgweight", ""))
    return Record(
        title=" ".join(row["objectname"].split()),
        line=line,
        year=year(row.get("version_yearpublished", "")) or year(row.get("yearpublished", "")),
        identifier=identifier(row.get("barcode", "")) or "",
        data=filled(
            format=kinds.get(row.get("itemtype", ""), ""),
            min_players=whole(row.get("minplayers", "")) or None,
            max_players=whole(row.get("maxplayers", "")) or None,
            minutes=whole(row.get("playingtime", "")) or None,
            min_age=whole(row.get("bggrecagerange", "")) or None,
            complexity=f"{weight:.1f}" if weight else "",
            # Only filled in for a game of which someone picked the version they have.
            edition=row.get("version_nickname", ""),
            publisher=row.get("version_publishers", ""),
        ),
        group=next((name for key, name in lists if row.get(key) == "1"), "Other"),
        owned=row.get("own") == "1",
        copies=whole(row.get("quantity", "")) or 1,
        location=row.get("invlocation", ""),
        acquired_on=day(row.get("acquisitiondate", "")),
        store=row.get("acquiredfrom", ""),
        price=amount(row.get("pricepaid", "")),
        currency=row.get("pp_currency", ""),
        # In another currency than what was paid, it would be taken for that one.
        value=amount(row.get("currvalue", "")) if row.get("cv_currency") == row.get("pp_currency") else None,
        notes="\n".join(plain(row[key]) for key in ("comment", "conditiontext", "privatecomment") if row.get(key)),
        rating=rating(row.get("rating", ""), out_of=10),
        source_id=row["objectid"],
    )
