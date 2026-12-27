"""What the names in a JSON export mean, in the words of schema.org.

There is no standard file for lists of what people own. There is one for saying what a thing is: schema.org's
vocabulary, in JSON-LD. A context beside the data says which of our names is which of its properties, so the file
stays plain JSON that is easy to read, and a program that knows JSON-LD gets books, films and games it understands.
What schema.org has no word for keeps our own."""

from dataclasses import dataclass

from hoardstuff import packages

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


def kind_of(lookup: str) -> Kind:
    """As its type's package says. Anything is at least a product."""
    said = packages.about(lookup).get("schema", {})
    return Kind(
        [f"schema:{name}" for name in said.get("types", ["Product"])],
        {ours: f"schema:{theirs}" for ours, theirs in said.get("names", {}).items()},
    )
