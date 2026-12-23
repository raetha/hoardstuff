from hoardstuff.plugins import (
    Plugin,
    Record,
    amount,
    day,
    filled,
    identifier,
    plain,
    rating,
    read_rows,
    whole,
    year,
)  # fmt: skip


class BoardGameGeek(Plugin):
    key, name, kinds = "bgg", "BoardGameGeek", ("boardgames",)
    about = "Your games, wish list, and what you paid."
    file_help = "On your Collection page, signed in: Download board games. That includes your private notes and prices."

    def recognises(self, file):
        return file.has("objectname", "objectid", "own")

    def read_file(self, file):
        return read_rows(self.key, file, record_of)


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
        title=row["objectname"],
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
        ),
        group=next((name for key, name in lists if row.get(key) == "1"), "Other"),
        owned=row.get("own") == "1",
        copies=whole(row.get("quantity", "")) or 1,
        location=row.get("invlocation", ""),
        acquired_on=day(row.get("acquisitiondate", "")),
        store=row.get("acquiredfrom", ""),
        price=amount(row.get("pricepaid", "")),
        currency=row.get("pp_currency", ""),
        notes="\n".join(plain(row[key]) for key in ("comment", "conditiontext", "privatecomment") if row.get(key)),
        rating=rating(row.get("rating", ""), out_of=10),
        source_id=row["objectid"],
    )
