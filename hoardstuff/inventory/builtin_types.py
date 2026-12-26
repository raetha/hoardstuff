"""The collection types every server starts with. Copied into the database after each migration.

A field's key names its value inside Item.data, so renaming one loses what people entered. One with `work` is
the same for every edition. One with `only` is asked for just those formats, and one with `hint` explains itself.
Words in _() are kept in English and translated when shown: see wording.py.
`view` is how a collection opens, and `sections` what it is divided by: see sections.py. `additions` is what things
that belong with another one are called, if there are any: see additions.py.
A text or list with `pick` can be chosen above the collection, among the values that things in it have: narrowing.py.
One with `private` is only for its owner and the collection's managers: see private.py.
The List view shows those with `column`: see columns.py. The insurance report names those too, but only the lists
and private ones that have `report`. One with `spans` holds the seasons of a series: see
seasons.py."""

from django.utils.translation import gettext_noop as _

from hoardstuff import card_games
from hoardstuff.lookup.platforms import NAMES as PLATFORMS
from hoardstuff.lookup.platforms import SHOPS

GRADERS = ["PSA", "BGS", "CGC", "SGC", "TAG", _("Other")]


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
        "name": _("Books"),
        "noun": _("book"),
        "maker_label": _("Author"),
        "shape": "book",
        "view": "shelf",
        "sections": "",
        "additions": "",
        "lookup": "books",
        "signable": True,
        "fields": [
            choice(
                "format",
                _("Format"),
                [_("Hardcover"), _("Paperback"), _("Ebook"), _("Audiobook")],
                filter=True,
                column=True,
            ),
            text("edition", _("Edition")),
            text("file", _("File or app"), only=["Ebook", "Audiobook"], hint=_("Such as EPUB, Kindle or Audible.")),
            text("narrator", _("Read by"), only=["Audiobook"]),
            number("length", _("Length"), unit=_("min"), only=["Audiobook"]),
            text("publisher", _("Publisher"), column=True),
            text("published", _("Published")),
            number("pages", _("Pages"), column=True),
            text("language", _("Language")),
            several("subjects", _("Subjects"), work=True),
            long("summary", _("Summary"), work=True),
        ],
    },
    {
        "slug": "dvds",
        "name": _("DVDs & Blu-rays"),
        "noun": _("disc"),
        "maker_label": _("Director"),
        "shape": "case",
        "view": "covers",
        "sections": "",
        "additions": "",
        "lookup": "screen",
        "signable": True,
        "fields": [
            choice("format", _("Format"), ["DVD", "Blu-ray", "4K Ultra HD", _("Digital")], filter=True, column=True),
            text("edition", _("Edition")),
            several(
                "seasons",
                _("Seasons in it"),
                spans=True,
                column=_("Seasons"),
                hint=_("For a series, such as 1-3, 5. Specials are 0."),
            ),
            number("season_count", _("Seasons in all"), work=True, hint=_("How many the series has so far.")),
            number("runtime", _("Running time"), unit=_("min"), column=True),
            several("cast", _("Cast"), work=True),
            several("genre", _("Genre"), work=True, column=True),
            text("studio", _("Studio")),
            text("certificate", _("Certificate")),
            text("region", _("Region")),
            number("discs", _("Discs")),
            long("summary", _("Summary"), work=True),
        ],
    },
    {
        "slug": "music",
        "name": _("Music"),
        "noun": _("album"),
        "maker_label": _("Artist"),
        "shape": "sleeve",
        "view": "covers",
        "sections": "",
        "additions": "",
        "lookup": "music",
        "signable": True,
        "fields": [
            choice(
                "format",
                _("Format"),
                ["CD", "LP", _('7" single'), _("Cassette"), _("Digital")],
                filter=True,
                column=True,
            ),
            text("edition", _("Edition")),
            text("label", _("Label"), column=True),
            text("catalogue_number", _("Catalogue number")),
            text("country", _("Country")),
            several("genre", _("Genre"), work=True, column=True),
            number("discs", _("Discs")),
            long("tracks", _("Tracks")),
        ],
    },
    {
        "slug": "board-games",
        "name": _("Board games"),
        "noun": _("game"),
        "maker_label": _("Designer"),
        "shape": "box",
        "view": "shelf",
        "sections": "",
        "additions": _("Expansions"),
        "lookup": "boardgames",
        "signable": True,
        "fields": [
            choice("format", _("Kind"), [_("Base game"), _("Expansion"), _("Accessory")], filter=True, column=True),
            text("edition", _("Edition")),
            number("min_players", _("Fewest players"), column=_("Players"), upto="max_players"),
            number("max_players", _("Most players")),
            number("minutes", _("Playing time"), unit=_("min"), column=True),
            number("min_age", _("Age from"), unit=_("years"), column=True),
            text("complexity", _("Complexity (1 to 5)"), column=_("Complexity")),
            text("publisher", _("Publisher")),
            several("mechanics", _("Mechanics"), work=True),
            long("summary", _("Summary"), work=True),
        ],
    },
    {
        "slug": "video-games",
        "name": _("Video games"),
        "noun": _("game"),
        "maker_label": _("Developer"),
        "shape": "case",
        "view": "covers",
        "sections": "",
        "additions": _("Add-ons"),
        "lookup": "videogames",
        "signable": True,
        "fields": [
            choice("platform", _("Platform"), PLATFORMS, filter=True, column=True),
            choice(
                "format",
                _("Format"),
                [_("Disc"), _("Cartridge"), _("Floppy disk"), _("Cassette"), _("Digital")],
                column=True,
            ),
            choice(
                "shop",
                _("Shop or launcher"),
                [*SHOPS, _("Other")],
                only=["Digital"],
                hint=_("Where a digital copy is."),
                column=_("Shop"),
            ),
            choice(
                "complete",
                _("What you have"),
                [_("Sealed"), _("Complete"), _("Box, no manual"), _("Game only")],
                column=True,
            ),
            text("edition", _("Edition")),
            text("publisher", _("Publisher")),
            text("region", _("Region")),
            several("genre", _("Genre"), work=True, column=True),
            several("modes", _("Ways to play"), work=True),
            number("max_players", _("Most players")),
            text("age_rating", _("Age rating")),
            long("summary", _("Summary"), work=True),
        ],
    },
    {
        "slug": "comics",
        "name": _("Comics"),
        "noun": _("comic"),
        "maker_label": _("Writer"),
        "shape": "book",
        "view": "covers",
        "sections": "",
        "additions": "",
        "lookup": "comics",
        "signable": True,
        "fields": [
            choice(
                "format",
                _("Format"),
                [_("Single issue"), _("Paperback"), _("Hardcover"), _("Digital")],
                filter=True,
                column=True,
            ),
            text("file", _("File or app"), only=["Digital"], hint=_("Such as CBZ, Marvel Comics or Kindle.")),
            text("edition", _("Cover or printing"), hint=_("Such as a variant cover, or a second printing.")),
            several("artists", _("Art"), work=True),
            text("publisher", _("Publisher"), column=True),
            text("published", _("Published"), column=True),
            number("pages", _("Pages")),
            text("grade", _("Grade"), hint=_("Such as 9.8."), column=True),
            text("graded_by", _("Graded by"), hint=_("Such as CGC, for a comic sealed in a case.")),
            text("certificate_number", _("Certificate number")),
            several("arcs", _("Story arcs"), work=True),
            several("characters", _("Characters"), work=True),
            several("genre", _("Genre"), work=True),
            text("age_rating", _("Age rating")),
            text("language", _("Language")),
            long("summary", _("Summary"), work=True),
        ],
    },
    {
        "slug": "lego",
        "name": _("LEGO sets"),
        "noun": _("set"),
        "maker_label": _("Theme"),
        "shape": "box",
        "view": "covers",
        "sections": "",
        "additions": "",
        "lookup": "lego",
        "signable": True,
        "fields": [
            text("set_number", _("Set number"), column=True),
            choice(
                "state",
                _("What you have"),
                [_("Sealed"), _("Complete"), _("No box"), _("Parts missing")],
                filter=True,
                column=True,
            ),
            choice("built", _("Built"), [_("Built"), _("In pieces")], column=True),
            number("pieces", _("Pieces"), column=True),
            number("minifigs", _("Minifigures"), column=True),
            text("subtheme", _("Subtheme")),
            number("min_age", _("Age from"), unit=_("years")),
        ],
    },
    {
        # Who made a card is its game, so that the printings of one card are editions of it. The set is its series.
        "slug": "card-games",
        "name": _("Collectible card games"),
        "noun": _("card"),
        "maker_label": _("Game"),
        "shape": "card",
        "view": "album",
        "sections": "maker",
        "additions": "",
        "lookup": "cards",
        "signable": True,
        "fields": [
            choice(
                "finish",
                _("Finish"),
                card_games.finishes(),
                filter=True,
                column=True,
            ),
            text("rarity", _("Rarity"), column=True),
            text("edition", _("Edition"), hint=_("Such as 1st Edition or Unlimited.")),
            text("language", _("Language")),
            text("kind", _("Kind of card"), work=True, column=_("Kind")),
            several("colors", _("Colors"), work=True, pick=True),
            text("artist", _("Artist")),
            choice("graded_by", _("Graded by"), GRADERS),
            text("grade", _("Grade"), column=True),
            text("certificate_number", _("Certificate number")),
            long("rules", _("What it does"), work=True),
        ],
    },
    {
        "slug": "sports-cards",
        "name": _("Sports cards"),
        "noun": _("sports card"),
        "maker_label": _("Brand"),
        "shape": "card",
        "view": "album",
        "sections": "data.sport",
        "additions": "",
        "lookup": "sportscards",
        "signable": True,
        "fields": [
            choice(
                "sport",
                _("Sport"),
                [
                    _("Baseball"),
                    _("Basketball"),
                    _("Football"),
                    _("Hockey"),
                    _("Soccer"),
                    _("Racing"),
                    _("Wrestling"),
                    _("Other"),
                ],
                filter=True,
                column=True,
            ),
            text("team", _("Team"), column=True),
            text("parallel", _("Parallel or insert"), hint=_("Such as Refractor.")),
            choice("rookie", _("Rookie card"), [_("Yes"), _("No")]),
            text("print_run", _("Numbered"), hint=_("Such as 17/99.")),
            choice("graded_by", _("Graded by"), GRADERS),
            text("grade", _("Grade"), column=True),
            text("certificate_number", _("Certificate number")),
        ],
    },
    {
        "slug": "coins",
        "name": _("Coins & banknotes"),
        "noun": _("coin"),
        "maker_label": _("Country"),
        "shape": "coin",
        "view": "album",
        "sections": "maker",
        "additions": "",
        "lookup": "coins",
        "signable": False,
        "fields": [
            choice("kind", _("Kind"), [_("Coin"), _("Banknote"), _("Token"), _("Medal")], filter=True),
            text("face_value", _("Face value"), column=True),
            text("mint_mark", _("Mint mark"), pick=True, column=True),
            text(
                "variety",
                _("Variety or error"),
                hint=_("Such as VDB, doubled die or no mint mark."),
                pick=True,
                column=True,
            ),
            text("catalogue_number", _("Catalogue number"), hint=_("Such as KM# 110 or Pick 35."), column=True),
            text("numista", _("Numista number"), hint=_("Such as N# 1234, from numista.com.")),
            choice(
                "grade",
                _("Grade"),
                [
                    _("Good"),
                    _("Very good"),
                    _("Fine"),
                    _("Very fine"),
                    _("Extremely fine"),
                    _("About uncirculated"),
                    _("Uncirculated"),
                    _("Proof"),
                ],
                column=True,
            ),
            choice("graded_by", _("Graded by"), ["PCGS", "NGC", "ANACS", "ICG", "PMG", _("Other")]),
            text("certificate_number", _("Certificate number")),
            text("material", _("Material")),
            number("weight", _("Weight"), unit=_("g")),
            number("diameter", _("Diameter"), unit=_("mm")),
            number("mintage", _("How many were made")),
        ],
    },
    {
        "slug": "stamps",
        "name": _("Stamps"),
        "noun": _("stamp"),
        "maker_label": _("Country"),
        "shape": "stamp",
        "view": "album",
        "sections": "maker",
        "additions": "",
        "lookup": "stamps",
        "signable": False,
        "fields": [
            choice(
                "state",
                _("State"),
                [_("Mint, never hinged"), _("Mint, hinged"), _("No gum"), _("Used"), _("On cover")],
                filter=True,
                column=True,
            ),
            choice(
                "format",
                _("Format"),
                [_("Single"), _("Pair or strip"), _("Block"), _("Sheet"), _("Booklet"), _("First day cover")],
            ),
            text("face_value", _("Face value"), column=True),
            text("catalogue_number", _("Catalogue number"), hint=_("Such as Scott 120 or Michel 45."), column=True),
            text(
                "variety",
                _("Variety or error"),
                hint=_("Such as inverted centre or missing colour."),
                pick=True,
                column=True,
            ),
            text("colour", _("Colour")),
            text("perforation", _("Perforation")),
            text("watermark", _("Watermark")),
        ],
    },
    {
        # The fields of these two follow Object ID: see "Art and jewelry" in docs/architecture.md.
        "slug": "art",
        "name": _("Art"),
        "noun": _("artwork"),
        "maker_label": _("Artist"),
        "shape": "object",
        "view": "covers",
        "sections": "",
        "additions": "",
        "lookup": "art",
        "signable": True,
        "fields": [
            choice(
                "format",
                _("Kind"),
                [
                    _("Painting"),
                    _("Drawing"),
                    _("Print"),
                    _("Photograph"),
                    _("Sculpture"),
                    _("Ceramics"),
                    _("Glass"),
                    _("Textile"),
                    _("Mixed media"),
                    _("Digital"),
                    _("Other"),
                ],
                filter=True,
                column=True,
            ),
            choice(
                "original",
                _("Original or reproduction"),
                [_("Original"), _("Limited edition"), _("Reproduction")],
                hint=_("A limited edition is one of a fixed number of prints or casts."),
                filter=True,
            ),
            text("print_run", _("Numbered"), hint=_("Such as 12/50, often in pencil below a print."), report=True),
            text("medium", _("Made with"), hint=_("Such as oil on canvas, or bronze."), column=True),
            several("shows", _("Subject"), hint=_("Such as flowers, a harbour or a portrait."), pick=True),
            text("size", _("Size"), hint=_("Such as 40 × 60 cm, or 16 × 24 in. Height first."), column=True),
            choice("framed", _("Framed"), [_("Yes"), _("No")]),
            text("period", _("Style or period"), hint=_("Such as Art Deco, or about 1890.")),
            choice("commissioned", _("Made for you"), [_("Yes"), _("No")], hint=_("Whether it was commissioned.")),
            text("markings", _("Marks"), hint=_("What is written or stamped on it, and where."), report=True),
            choice("authenticity", _("Certificate of authenticity"), [_("Yes"), _("No")]),
            long("summary", _("About it"), hint=_("What it looks like, or the story behind it.")),
            long(
                "provenance",
                _("Where it came from"),
                hint=_("Who had it before you. Only its owner and the collection's managers see this."),
                private=True,
            ),
        ],
    },
    {
        "slug": "jewelry",
        "name": _("Jewelry"),
        "noun": _("piece of jewelry"),
        "maker_label": _("Maker"),
        "shape": "object",
        "view": "covers",
        "sections": "",
        "additions": "",
        "lookup": "jewelry",
        "signable": False,
        "fields": [
            choice(
                "format",
                _("Kind"),
                [
                    _("Ring"),
                    _("Earrings"),
                    _("Necklace"),
                    _("Pendant"),
                    _("Bracelet"),
                    _("Brooch or pin"),
                    _("Watch"),
                    _("Cufflinks"),
                    _("Set"),
                    _("Other"),
                ],
                filter=True,
                column=True,
            ),
            several(
                "metals",
                _("Metal"),
                hint=_("Such as 18k gold, sterling silver."),
                pick=True,
                column=True,
                report=True,
            ),
            several("stones", _("Stones"), hint=_("Such as diamond, pearl."), pick=True, column=True, report=True),
            text("carats", _("Weight of the stones"), hint=_("Such as 0.5 ct in all."), report=True),
            text("size", _("Size"), hint=_("Such as ring size 7, or 45 cm long."), report=True),
            number("weight", _("Weight"), unit=_("g")),
            text("period", _("Style or period"), hint=_("Such as Art Deco, or about 1890.")),
            text("markings", _("Marks"), hint=_("Such as 925, 750 or a maker's mark."), report=True),
            text("graded_by", _("Report or certificate from"), hint=_("Such as GIA, for a diamond.")),
            text("certificate_number", _("Certificate number"), report=True),
            text(
                "serial_number",
                _("Serial number"),
                hint=_("For a watch. Only its owner and the collection's managers see this."),
                private=True,
                report=True,
            ),
            long("summary", _("About it"), hint=_("What it looks like, or the story behind it.")),
            long(
                "provenance",
                _("Where it came from"),
                hint=_("Who had it before you. Only its owner and the collection's managers see this."),
                private=True,
            ),
        ],
    },
]


def _stored(alias: str) -> dict:
    from .models import CollectionType

    slugs = [spec["slug"] for spec in BUILTIN_TYPES]
    return {kind.slug: kind for kind in CollectionType.objects.using(alias).filter(slug__in=slugs)}


def _differs(spec: dict, kind) -> bool:
    return kind is None or not kind.builtin or any(getattr(kind, name) != value for name, value in spec.items())


def outdated(alias: str) -> bool:
    """Whether the types in the database aren't the ones above."""
    stored = _stored(alias)
    return any(_differs(spec, stored.get(spec["slug"])) for spec in BUILTIN_TYPES)


def save(alias: str) -> None:
    """Copies the types above into the database."""
    from .models import CollectionType

    kinds = CollectionType.objects.using(alias)
    stored = _stored(alias)
    for spec in BUILTIN_TYPES:
        kind = stored.get(spec["slug"])
        if kind and not kind.builtin:  # someone made their own before there was one: theirs stays as it is
            number = 2
            while kinds.filter(slug=f"{spec['slug']}-{number}").exists():
                number += 1
            kind.slug = f"{spec['slug']}-{number}"
            kind.save(update_fields=["slug"])
            kind = None
        if _differs(spec, kind):
            kinds.update_or_create(slug=spec["slug"], defaults={**spec, "builtin": True, "created_by": None})
