"""The collection types every server starts with. Copied into the database after each migration.

A field's key names its value inside Item.data, so renaming one loses what people entered."""


def text(key, label, **more):
    return {"key": key, "label": label, "kind": "text", **more}


def number(key, label, **more):
    return {"key": key, "label": label, "kind": "number", **more}


def choice(key, label, options, **more):
    return {"key": key, "label": label, "kind": "choice", "options": options, **more}


def long(key, label, **more):
    return {"key": key, "label": label, "kind": "long", **more}


BUILTIN_TYPES = [
    {
        "slug": "books",
        "name": "Books",
        "noun": "book",
        "maker_label": "Author",
        "shape": "book",
        "lookup": "books",
        "fields": [
            choice("format", "Format", ["Hardcover", "Paperback", "Ebook", "Audiobook"], filter=True),
            text("series", "Series"),
            text("series_number", "Number in series"),
            text("publisher", "Publisher"),
            text("published", "Published"),
            number("pages", "Pages"),
            text("language", "Language"),
            text("subjects", "Subjects"),
            long("summary", "Summary"),
        ],
    },
    {
        "slug": "dvds",
        "name": "DVDs & Blu-rays",
        "noun": "disc",
        "maker_label": "Director",
        "shape": "case",
        "lookup": "screen",
        "fields": [
            choice("format", "Format", ["DVD", "Blu-ray", "4K Ultra HD", "Digital"], filter=True),
            number("runtime", "Running time", unit="min"),
            text("cast", "Cast"),
            text("genre", "Genre"),
            text("studio", "Studio"),
            text("certificate", "Certificate"),
            text("region", "Region"),
            number("discs", "Discs"),
            long("summary", "Summary"),
        ],
    },
    {
        "slug": "music",
        "name": "Music",
        "noun": "album",
        "maker_label": "Artist",
        "shape": "sleeve",
        "lookup": "music",
        "fields": [
            choice("format", "Format", ["CD", "LP", '7" single', "Cassette", "Digital"], filter=True),
            text("label", "Label"),
            text("catalogue_number", "Catalogue number"),
            text("country", "Country"),
            text("genre", "Genre"),
            number("discs", "Discs"),
            long("tracks", "Tracks"),
        ],
    },
    {
        "slug": "board-games",
        "name": "Board games",
        "noun": "game",
        "maker_label": "Designer",
        "shape": "box",
        "lookup": "boardgames",
        "fields": [
            choice("format", "Kind", ["Base game", "Expansion", "Accessory"], filter=True),
            number("min_players", "Fewest players"),
            number("max_players", "Most players"),
            number("minutes", "Playing time", unit="min"),
            number("min_age", "Age from", unit="years"),
            text("complexity", "Complexity (1 to 5)"),
            text("publisher", "Publisher"),
            text("mechanics", "Mechanics"),
            long("summary", "Summary"),
        ],
    },
]
