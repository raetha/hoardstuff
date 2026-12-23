"""The collection types every server starts with. Copied into the database after each migration.

A field's key names its value inside Item.data, so renaming one loses what people entered. One with `work` is
the same for every edition. One with `only` is asked for just those formats, and one with `hint` explains itself.
The List view shows those with `column`: see columns.py. One with `spans` holds the seasons of a series: see
seasons.py."""

from hoardstuff.lookup.platforms import NAMES as PLATFORMS

GRADERS = ["PSA", "BGS", "CGC", "SGC", "TAG", "Other"]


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
            several(
                "seasons",
                "Seasons in it",
                spans=True,
                column="Seasons",
                hint="For a series, such as 1-3, 5. Specials are 0.",
            ),
            number("season_count", "Seasons in all", work=True, hint="How many the series has so far."),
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
            text("certificate_number", "Certificate number"),
            several("arcs", "Story arcs", work=True),
            several("characters", "Characters", work=True),
            several("genre", "Genre", work=True),
            text("age_rating", "Age rating"),
            text("language", "Language"),
            long("summary", "Summary", work=True),
        ],
    },
    {
        "slug": "lego",
        "name": "LEGO sets",
        "noun": "set",
        "maker_label": "Theme",
        "shape": "box",
        "lookup": "lego",
        "signable": True,
        "fields": [
            text("set_number", "Set number", column=True),
            choice(
                "state", "What you have", ["Sealed", "Complete", "No box", "Parts missing"], filter=True, column=True
            ),
            choice("built", "Built", ["Built", "In pieces"], column=True),
            number("pieces", "Pieces", column=True),
            number("minifigs", "Minifigures", column=True),
            text("subtheme", "Subtheme"),
            number("min_age", "Age from", unit="years"),
        ],
    },
    {
        # Who made a card is its game, so that the printings of one card are editions of it. The set is its series.
        "slug": "card-games",
        "name": "Collectible card games",
        "noun": "card",
        "maker_label": "Game",
        "shape": "card",
        "lookup": "cards",
        "signable": True,
        "fields": [
            choice("finish", "Finish", ["Regular", "Foil", "Reverse holo", "Etched foil"], filter=True, column=True),
            text("rarity", "Rarity", column=True),
            text("edition", "Edition", hint="Such as 1st Edition or Unlimited."),
            text("language", "Language"),
            text("kind", "Kind of card", work=True, column="Kind"),
            text("artist", "Artist"),
            choice("graded_by", "Graded by", GRADERS),
            text("grade", "Grade", column=True),
            text("certificate_number", "Certificate number"),
            long("rules", "What it does", work=True),
        ],
    },
    {
        "slug": "sports-cards",
        "name": "Sports cards",
        "noun": "sports card",
        "maker_label": "Brand",
        "shape": "card",
        "lookup": "sportscards",
        "signable": True,
        "fields": [
            choice(
                "sport",
                "Sport",
                ["Baseball", "Basketball", "Football", "Hockey", "Soccer", "Racing", "Wrestling", "Other"],
                filter=True,
                column=True,
            ),
            text("team", "Team", column=True),
            text("parallel", "Parallel or insert", hint="Such as Refractor."),
            choice("rookie", "Rookie card", ["Yes", "No"]),
            text("print_run", "Numbered", hint="Such as 17/99."),
            choice("graded_by", "Graded by", GRADERS),
            text("grade", "Grade", column=True),
            text("certificate_number", "Certificate number"),
        ],
    },
    {
        "slug": "coins",
        "name": "Coins & banknotes",
        "noun": "coin",
        "maker_label": "Country",
        "shape": "card",
        "lookup": "coins",
        "signable": False,
        "fields": [
            choice("kind", "Kind", ["Coin", "Banknote", "Token", "Medal"], filter=True, column=True),
            text("face_value", "Face value", column=True),
            text("mint_mark", "Mint mark"),
            text("catalogue_number", "Catalogue number", hint="Such as KM# 110 or Pick 35.", column=True),
            text("numista", "Numista number", hint="Such as N# 1234, from numista.com."),
            choice(
                "grade",
                "Grade",
                [
                    "Good",
                    "Very good",
                    "Fine",
                    "Very fine",
                    "Extremely fine",
                    "About uncirculated",
                    "Uncirculated",
                    "Proof",
                ],
                column=True,
            ),
            choice("graded_by", "Graded by", ["PCGS", "NGC", "ANACS", "ICG", "PMG", "Other"]),
            text("certificate_number", "Certificate number"),
            text("material", "Material"),
            number("weight", "Weight", unit="g"),
            number("diameter", "Diameter", unit="mm"),
            number("mintage", "How many were made"),
        ],
    },
    {
        "slug": "stamps",
        "name": "Stamps",
        "noun": "stamp",
        "maker_label": "Country",
        "shape": "card",
        "lookup": "stamps",
        "signable": False,
        "fields": [
            choice(
                "state",
                "State",
                ["Mint, never hinged", "Mint, hinged", "No gum", "Used", "On cover"],
                filter=True,
                column=True,
            ),
            choice("format", "Format", ["Single", "Pair or strip", "Block", "Sheet", "Booklet", "First day cover"]),
            text("face_value", "Face value", column=True),
            text("catalogue_number", "Catalogue number", hint="Such as Scott 120 or Michel 45.", column=True),
            text("colour", "Colour"),
            text("perforation", "Perforation"),
            text("watermark", "Watermark"),
        ],
    },
]
