"""What the answers of the API look like, as JSON Schema, which OpenAPI 3.1 uses too. The tests hold every answer
against these, so what the description says is what a program gets.

What an answer can have more later is not a mistake in an old program, so each says that it can have other names too."""

NAMED: dict[str, dict] = {}  # what the description lists once and refers to

TEXT = {"type": "string"}
NUMBER = {"type": "integer"}
MONEY = {"type": "number"}
YES = {"type": "boolean"}
DAY = {"type": "string", "format": "date"}
MOMENT = {"type": "string", "format": "date-time"}


def said(shape: dict, about: str) -> dict:
    return shape | {"description": about}


def maybe(shape: dict, about: str = "") -> dict:
    """What can also be null."""
    if isinstance(shape.get("type"), str):
        found = shape | {"type": [shape["type"], "null"]}
    else:
        found = {"anyOf": [shape, {"type": "null"}]}
    return said(found, about) if about else found


def many(shape: dict, about: str = "") -> dict:
    return {"type": "array", "items": shape} | ({"description": about} if about else {})


def thing(about: str = "", *, sometimes=(), **parts) -> dict:
    """An object. It always has all its *parts*, except for those that are only there *sometimes*."""
    return {
        "type": "object", **({"description": about} if about else {}), "properties": parts,
        "required": [name for name in parts if name not in sometimes],
    }  # fmt: skip


def named(name: str, shape: dict) -> dict:
    NAMED[name] = shape
    return {"$ref": f"#/components/schemas/{name}"}


def page_of(shape: dict) -> dict:
    return thing(
        items=many(shape),
        total=said(NUMBER, "How many there are on all pages."),
        page=NUMBER,
        pages=NUMBER,
        next=maybe(TEXT, "The address of the next page, or null on the last one."),
    )


PROBLEM = named(
    "Problem",
    thing(
        "What went wrong, as RFC 9457 describes it.",
        sometimes=("fields",),
        type=TEXT,
        status=NUMBER,
        code=said(TEXT, "For programs: it stays the same in every language and version."),
        detail=said(TEXT, "For people, in the language of whoever the program is there for."),
        fields={
            "type": "object",
            "additionalProperties": many(TEXT),
            "description": "What is wrong with each part of what was sent, by its name.",
        },  # fmt: skip
    ),
)
PERSON = named("Person", thing(id=NUMBER, name=TEXT))
LABELLED = named(
    "Labelled",
    thing(
        "A word that HoardStuff keeps, and the same as people read it. Send and compare `value`, and show `label`, "
        "which can be translated.",
        value=TEXT,
        label=TEXT,
    ),
)
FIELD = named(
    "Field",
    thing(
        "A detail that the things in a collection can have.",
        name=said(
            TEXT,
            "Where it is on a thing: `title` is at the top, and `details.pages` is `pages` inside `details`. What "
            "starts with `details.my-` was added by the collection's owner.",
        ),
        label=LABELLED,
        kind=said(
            TEXT,
            "text, long (text with lines), number, choice, date, list (of texts), money, tick (yes or no) or person. "
            "There can be more later: show one that you don't know as text.",
        ),
        options=many(LABELLED, "For a choice: what can be chosen."),
        unit=maybe(LABELLED),
        private=said(YES, "Only the thing's owner and the collection's managers see it."),
        about_copy=said(YES, "It is about this copy, and not about every one of these."),
    ),
)
TYPE = named(
    "Type",
    thing(
        "What a collection is of. Types come from packages that a server adds and from people who make their own, so "
        "expect ones that you have never heard of: their fields say what they keep.",
        key=said(TEXT, "Stays the same. It is the package's name for types that come with one."),
        name=LABELLED,
        noun=said(TEXT, "What one of them is called, in English."),
        built_in=said(YES, "Whether it comes with a package, or someone made it here."),
        lookup=said(TEXT, "What kind of thing is looked up for it, such as `books`, or `none`."),
        shape=said(TEXT, "What one looks like on a shelf, such as `book`, `card` or `box`."),
        offered=said(YES, "Whether new collections can be of this type."),
        statuses=many(LABELLED, "How far someone can be with one. Empty when that isn't kept for this type."),
        fields=many(FIELD),
    ),
)
COLLECTION = named(
    "Collection",
    thing(
        sometimes=("fields",),
        id=NUMBER,
        name=TEXT,
        type=said(TEXT, "The key of its type."),
        owner=PERSON,
        role=said(TEXT, "What you may do: `owner`, `manager` (change everything), `member` (add things, and change "
                        "your own) or `viewer`."),
        belongs_to_everyone=said(YES, "What nobody in particular has in here is everyone's who shares it."),
        color=said(TEXT, "The name of the colour of its wall."),
        things=said(NUMBER, "How many there are in it."),
        created_at=MOMENT,
        page=said(TEXT, "Its page for people, on this server."),
        fields=many(FIELD, "What a thing in here can have: those of the type and what its owner added. Only when you "
                           "ask for one collection."),
    ),
)  # fmt: skip
PLACE = named(
    "Place",
    thing(
        "Where things are kept. You only ever see your own places and those of your family.",
        id=NUMBER,
        name=TEXT,
        path=many(TEXT, "From the outside in, and ending with its own name."),
        inside=maybe(NUMBER, "The place that it is in."),
        family=maybe(PERSON, "The family that it belongs to, or null when it is your own."),
        note=TEXT,
        code=said(TEXT, "What a label printed for it says."),
        things=said(NUMBER, "How many things are in it, or in a place inside it."),
    ),
)
PICTURE = named(
    "Picture",
    thing(
        "The addresses want the same token as everything else. A picture never changes, and a new one gets another "
        "address.",
        name=TEXT,
        address=TEXT,
        medium=TEXT,
        small=TEXT,
        caption=TEXT,
        width=NUMBER,
        height=NUMBER,
        cover=said(YES, "Whether it is the one that stands for the thing."),
        own=said(YES, "Whether someone here added it, instead of a source."),
    ),
)
ITEM = named(
    "Item",
    thing(
        "A thing in a collection. What you may not know of it isn't there: a part that only its owner and the "
        "collection's managers see is left out, and `withheld` is true.",
        sometimes=("acquired_on", "store", "price", "value", "valued_on", "notes", "worth", "tags"),
        id=NUMBER,
        collection=NUMBER,
        type=said(TEXT, "The key of its type."),
        title=TEXT,
        maker=said(TEXT, "Who made it: an author, a studio, a brand. Several have commas between them."),
        year=maybe(NUMBER),
        identifier=said(TEXT, "Its barcode, ISBN or number."),
        amazon=TEXT,
        series=TEXT,
        series_number=TEXT,
        details=said(
            {"type": "object", "additionalProperties": {"type": ["string", "number", "boolean", "array", "object"]}},
            "What its collection's fields add, by key. Only what is filled in.",
        ),
        owner=maybe(PERSON, "Whose it is, or null when it is everyone's who shares the collection."),
        condition=TEXT,
        copies=NUMBER,
        signed=YES,
        signed_by=TEXT,
        withheld=said(YES, "Whether something was left out because you may not know it."),
        acquired_on=maybe(DAY),
        store=TEXT,
        price=maybe(MONEY, "What all copies cost, in the server's currency."),
        value=maybe(MONEY, "What someone said all copies are worth."),
        valued_on=maybe(DAY),
        notes=TEXT,
        worth=maybe(
            thing(
                amount=MONEY,
                on=maybe(DAY, "From when that is."),
                source=maybe(TEXT, "Who says so, or null when it is someone's own value."),
                url=TEXT,
            ),
            "What all copies are worth now: someone's own value, or else the market price.",
        ),
        place=maybe(thing(id=NUMBER, path=many(TEXT)), "Where it is, or null when it has no place that you can see."),
        box=maybe(thing(id=NUMBER, title=TEXT), "The box set that it is in."),
        goes_with=many(NUMBER, "The things that it belongs with, such as the game of an expansion."),
        lent=maybe(
            thing(
                copies=said(NUMBER, "How many are lent out."),
                loans=many(
                    thing(id=NUMBER, to=TEXT, copies=NUMBER, lent_on=DAY, due_on=maybe(DAY)),
                    "The ones that you may know of.",
                ),
            ),
            "Null when every copy is at home, or the server doesn't have loans.",
        ),
        yours=thing(
            "What only you see: how far you are, and your own lists.",
            status=said(TEXT, "`wanted`, `reading`, `read` or `stopped`, for films and games too. Empty is unsaid."),
            rating=maybe(MONEY, "Out of 5."),
            review=TEXT,
            times=NUMBER,
            reads=many(thing(sometimes=("started", "finished"), started=DAY, finished=DAY)),
            pages_read=maybe(NUMBER),
            seconds_heard=maybe(NUMBER),
            lists=many(thing(id=NUMBER, name=TEXT)),
        ),
        tags=many(TEXT, "The codes of stickers and labels on it."),
        held_in=many(
            thing(bundle=NUMBER, plugin=TEXT, kind=TEXT, name=TEXT, part=TEXT, count=NUMBER),
            "What a plugin keeps that copies of it are in, such as a deck.",
        ),
        pictures=many(PICTURE),
        spine=maybe(thing(address=TEXT, ratio=said(MONEY, "Its width divided by its height."))),
        keywords=many(TEXT, "What was recognized in its pictures."),
        source=maybe(thing(key=TEXT, name=TEXT, id=TEXT, url=TEXT), "Where its details came from."),
        added_at=MOMENT,
        added_by=maybe(PERSON),
        changed_at=MOMENT,
        can=thing(change=YES, move=YES),
        page=said(TEXT, "Its page for people, on this server."),
        version=said(TEXT, "Another one as soon as anything above is different for you."),
    ),
)
BUNDLE = named(
    "Bundle",
    thing(
        "Something that a plugin keeps for a collection, such as a deck of cards or a coin book.",
        id=NUMBER,
        plugin=TEXT,
        kind=said(TEXT, "Which of the plugin's kinds it is."),
        name=TEXT,
        owner=maybe(PERSON),
        place=maybe(thing(id=NUMBER, path=many(TEXT))),
        data=said({"type": "object"}, "What the plugin says of it. Each plugin has its own names."),
        created_at=MOMENT,
        things=many(thing(item=NUMBER, part=TEXT, count=NUMBER)),
    ),
)
FILTER = named(
    "Filter",
    thing(
        name=said(TEXT, "What to put behind the question mark of `/items`."),
        label=TEXT,
        values=many(
            thing(value=TEXT, label=TEXT, things=said(NUMBER, "How many you would get."), picked=YES),
        ),
    ),
)
RANGE = named(
    "Range", thing(name=said(TEXT, "Use it as `from.` or `to.` with this behind it."), label=TEXT, unit=TEXT, dates=YES)
)
COUNTED = {
    "things": said(NUMBER, "How many there are."),
    "copies": said(NUMBER, "The same with every copy counted."),
    "worth": said(MONEY, "What you may know the worth of, added up, in the server's currency."),
}
SUMMARY = named(
    "Summary",
    thing(
        "Everything you can see in a few numbers, for a dashboard.",
        sometimes=("loans",),
        currency=said(TEXT, "As the server shows it, such as € or USD."),
        **COUNTED,
        collections=many(thing(id=NUMBER, name=TEXT, type=TEXT, **COUNTED)),
        loans=thing(
            "Not there when the server doesn't have loans.",
            lent=said(NUMBER, "What you keep track of and others have now."),
            late=said(NUMBER, "How many of those should have been back."),
            borrowed=said(NUMBER, "What you have from others."),
        ),
    ),
)
ABOUT = named(
    "About",
    thing(
        name=said(TEXT, "What the server is called."),
        server=said(TEXT, "Stays the same, also at another address."),
        version=said(TEXT, "Of HoardStuff. Show it, but go by the version in the address and by what is there."),
        you=PERSON,
        may_change=said(YES, "Whether this token is for changing things too."),
        language=TEXT,
        currency=TEXT,
        features=many(TEXT, "What this server has of `loans`, `lists`, `wish-lists` and the plugins with features."),
    ),
)
VERSIONS = thing(
    versions=said(
        {"type": "object", "additionalProperties": TEXT}, "The `version` of each thing, by its number as a text."
    ),
)
