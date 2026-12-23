"""The collection types every server starts with. Copied into the database after each migration.

A field's key names its value inside Item.data, so renaming one loses what people entered. One with `work` is
the same for every edition. One with `only` is asked for just those formats, and one with `hint` explains itself.
The List view shows those with `column`: see columns.py."""

from hoardstuff.lookup.platforms import NAMES as PLATFORMS


def text(key, label, **more):
    return {"key": key, "label": label, "kind": "text", **more}


def number(key, label, **more):
    return {"key": key, "label": label, "kind": "number", **more}


def choice(key, label, options, **more):
    return {"key": key, "label": label, "kind": "choice", "options": options, **more}


def long(key, label, **more):
    return {"key": key, "label": label, "kind": "long", **more}


def several(key, label, **more):
    """A list of short values, typed with commas between them."""
    return {"key": key, "label": label, "kind": "list", **more}


BUILTIN_TYPES = [
    {
        "slug": "books",
        "name": "Books",
        "noun": "book",
        "maker_label": "Author",
        "shape": "book",
        "lookup": "books",
        "signable": True,
        "fields": [
            choice("format", "Format", ["Hardcover", "Paperback", "Ebook", "Audiobook"], filter=True, column=True),
            text("edition", "Edition"),
            text("file", "File or app", only=["Ebook", "Audiobook"], hint="Such as EPUB, Kindle or Audible."),
            text("narrator", "Read by", only=["Audiobook"]),
            number("length", "Length", unit="min", only=["Audiobook"]),
            text("publisher", "Publisher", column=True),
            text("published", "Published"),
            number("pages", "Pages", column=True),
            text("language", "Language"),
            several("subjects", "Subjects", work=True),
            long("summary", "Summary", work=True),
        ],
    },
    {
        "slug": "dvds",
        "name": "DVDs & Blu-rays",
        "noun": "disc",
        "maker_label": "Director",
        "shape": "case",
        "lookup": "screen",
        "signable": True,
        "fields": [
            choice("format", "Format", ["DVD", "Blu-ray", "4K Ultra HD", "Digital"], filter=True, column=True),
            text("edition", "Edition"),
            number("runtime", "Running time", unit="min", column=True),
            several("cast", "Cast", work=True),
            several("genre", "Genre", work=True, column=True),
            text("studio", "Studio"),
            text("certificate", "Certificate"),
            text("region", "Region"),
            number("discs", "Discs"),
            long("summary", "Summary", work=True),
        ],
    },
    {
        "slug": "music",
        "name": "Music",
        "noun": "album",
        "maker_label": "Artist",
        "shape": "sleeve",
        "lookup": "music",
        "signable": True,
        "fields": [
            choice("format", "Format", ["CD", "LP", '7" single', "Cassette", "Digital"], filter=True, column=True),
            text("edition", "Edition"),
            text("label", "Label", column=True),
            text("catalogue_number", "Catalogue number"),
            text("country", "Country"),
            several("genre", "Genre", work=True, column=True),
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
        "signable": True,
        "fields": [
            choice("format", "Kind", ["Base game", "Expansion", "Accessory"], filter=True, column=True),
            text("edition", "Edition"),
            number("min_players", "Fewest players", column="Players", upto="max_players"),
            number("max_players", "Most players"),
            number("minutes", "Playing time", unit="min", column=True),
            number("min_age", "Age from", unit="years", column=True),
            text("complexity", "Complexity (1 to 5)", column="Complexity"),
            text("publisher", "Publisher"),
            several("mechanics", "Mechanics", work=True),
            long("summary", "Summary", work=True),
        ],
    },
    {
        "slug": "video-games",
        "name": "Video games",
        "noun": "game",
        "maker_label": "Developer",
        "shape": "case",
        "lookup": "videogames",
        "signable": True,
        "fields": [
            choice("platform", "Platform", PLATFORMS, filter=True, column=True),
            choice("format", "Format", ["Disc", "Cartridge", "Floppy disk", "Cassette", "Digital"], column=True),
            choice("complete", "What you have", ["Sealed", "Complete", "Box, no manual", "Game only"], column=True),
            text("edition", "Edition"),
            text("publisher", "Publisher"),
            text("region", "Region"),
            several("genre", "Genre", work=True, column=True),
            several("modes", "Ways to play", work=True),
            number("max_players", "Most players"),
            text("age_rating", "Age rating"),
            long("summary", "Summary", work=True),
        ],
    },
    {
        "slug": "comics",
        "name": "Comics",
        "noun": "comic",
        "maker_label": "Writer",
        "shape": "book",
        "lookup": "comics",
        "signable": True,
        "fields": [
            choice("format", "Format", ["Single issue", "Paperback", "Hardcover", "Digital"], filter=True, column=True),
            text("file", "File or app", only=["Digital"], hint="Such as CBZ, Marvel Comics or Kindle."),
            text("edition", "Cover or printing", hint="Such as a variant cover, or a second printing."),
            several("artists", "Art", work=True),
            text("publisher", "Publisher", column=True),
            text("published", "Published", column=True),
            number("pages", "Pages"),
            text("grade", "Grade", hint="Such as 9.8.", column=True),
            text("graded_by", "Graded by", hint="Such as CGC, for a comic sealed in a case."),
            text("grading_number", "Number on the case"),
            several("arcs", "Story arcs", work=True),
            several("characters", "Characters", work=True),
            several("genre", "Genre", work=True),
            text("age_rating", "Age rating"),
            text("language", "Language"),
            long("summary", "Summary", work=True),
        ],
    },
]
