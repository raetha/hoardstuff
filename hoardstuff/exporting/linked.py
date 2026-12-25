"""What the names in a JSON export mean, in the words of schema.org.

There is no standard file for lists of what people own. There is one for saying what a thing is: schema.org's
vocabulary, in JSON-LD. A context beside the data says which of our names is which of its properties, so the file
stays plain JSON that is easy to read, and a program that knows JSON-LD gets books, films and games it understands.
What schema.org has no word for keeps our own."""

from dataclasses import dataclass

CONTEXT = {
    "@version": 1.1,
    "@vocab": "https://raetha.github.io/hoardstuff/guide/export.html#",
    "schema": "https://schema.org/",
    "collections": "schema:hasPart",
    "items": "schema:hasPart",
    "name": "schema:name",
    "made_at": "schema:dateCreated",
    "owner": "schema:owner",
    "title": "schema:name",
    "maker": "schema:creator",
    "year": "schema:copyrightYear",
    "identifier": "schema:gtin",
    "series": "schema:isPartOf",
    "series_number": "schema:position",
    "acquired_on": "schema:purchaseDate",
    "pictures": "schema:image",
    "file": "schema:contentUrl",
    "caption": "schema:caption",
    "width": "schema:width",
    "height": "schema:height",
    "url": "schema:url",
    "details": "@nest",
    "summary": "schema:description",
    "genre": "schema:genre",
    "publisher": "schema:publisher",
}


@dataclass(frozen=True)
class Kind:
    types: list[str]
    context: dict  # what this kind of thing says differently


# By the lookup of a collection's type.
KINDS = {
    "books": Kind(
        ["schema:Book", "schema:Product"],
        {
            "maker": "schema:author", "identifier": "schema:isbn", "format": "schema:bookFormat",
            "edition": "schema:bookEdition", "published": "schema:datePublished", "pages": "schema:numberOfPages",
            "language": "schema:inLanguage", "subjects": "schema:about",
        },
    ),
    "screen": Kind(
        ["schema:Movie", "schema:Product"],
        {
            "maker": "schema:director", "cast": "schema:actor", "studio": "schema:productionCompany",
            "certificate": "schema:contentRating",
        },
    ),
    "music": Kind(
        ["schema:MusicAlbum", "schema:MusicRelease", "schema:Product"],
        {
            "maker": "schema:byArtist", "format": "schema:musicReleaseFormat", "label": "schema:recordLabel",
            "catalogue_number": "schema:catalogNumber",
        },
    ),
    "comics": Kind(
        ["schema:ComicIssue", "schema:Product"],
        {
            "maker": "schema:author", "artists": "schema:artist", "series_number": "schema:issueNumber",
            "published": "schema:datePublished", "pages": "schema:numberOfPages", "language": "schema:inLanguage",
            "edition": "schema:variantCover", "characters": "schema:character",
        },
    ),
    "boardgames": Kind(["schema:Game", "schema:Product"], {}),
    "lego": Kind(["schema:Product"], {"maker": "schema:category", "set_number": "schema:mpn"}),
    "cards": Kind(["schema:Product"], {"maker": "schema:category", "artist": "schema:creator"}),
    "art": Kind(
        ["schema:VisualArtwork", "schema:Product"],
        {
            "maker": "schema:artist", "format": "schema:artform", "medium": "schema:artMedium",
            "shows": "schema:about", "size": "schema:size",
        },
    ),
    "jewelry": Kind(
        ["schema:Product"],
        {
            "format": "schema:category", "metals": "schema:material", "size": "schema:size",
            "weight": "schema:weight", "serial_number": "schema:serialNumber",
        },
    ),
    "videogames": Kind(
        ["schema:VideoGame", "schema:Product"],
        {"platform": "schema:gamePlatform", "modes": "schema:playMode", "age_rating": "schema:contentRating"},
    ),
}  # fmt: skip


def kind_of(lookup: str) -> Kind:
    return KINDS.get(lookup, Kind(["schema:Product"], {}))
