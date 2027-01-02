"""What the answers of the API look like, as JSON Schema, which OpenAPI 3.1 uses too. The tests hold every answer
against these, so what the description says is what a program gets.

What an answer can have more later is not a mistake in an old program, so each says that it can have other names too."""

from django.utils.translation import gettext as _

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


KINDS = {
    "string": str, "integer": int, "number": int | float, "boolean": bool, "array": list, "object": dict,
    "null": type(None),
}  # fmt: skip


def _fits(shape: dict, value) -> bool:
    kinds = shape.get("type", [])
    for kind in [kinds] if isinstance(kinds, str) else kinds:
        if isinstance(value, KINDS[kind]) and (kind == "boolean" or not isinstance(value, bool)):
            return True
    return not kinds


def _wrong(shape: dict, value, name: str, found: dict) -> None:
    if "$ref" in shape:
        shape = NAMED[shape["$ref"].rpartition("/")[2]]
    if not _fits(shape, value):
        kinds = shape["type"] if isinstance(shape["type"], list) else [shape["type"]]
        found[name] = [_("This has to be: %(kinds)s.") % {"kinds": ", ".join(kinds)}]
    elif "enum" in shape and value not in shape["enum"]:
        found[name] = [_("This has to be one of: %(words)s.") % {"words": ", ".join(map(str, shape["enum"]))}]
    elif isinstance(value, dict):
        within = f"{name}." if name else ""
        parts, rest = shape.get("properties", {}), shape.get("additionalProperties", False)
        for key, one in value.items():
            if key in parts or rest:
                _wrong(parts.get(key, rest), one, f"{within}{key}", found)
            else:
                found[f"{within}{key}"] = [_("There is no such part.")]
        for key in shape.get("required", ()):
            if key not in value:
                found[f"{within}{key}"] = [_("This is needed.")]
    elif isinstance(value, list) and not all(_fits(shape.get("items", {}), one) for one in value):
        found[name] = [_("Not everything in this list can be used.")]


def wrong_in(shape: dict, sent: dict) -> dict[str, list[str]]:
    """What doesn't fit in something that a program sent, by its name. Knows as much of JSON Schema as is used here for
    what is taken. What isn't named is a mistake, unlike in an answer: leaving it out without a word would have someone
    think that it was saved."""
    found = {}
    _wrong(shape, sent, "", found)
    return found


PROBLEM = named(
    "Problem",
    thing(
        "What went wrong, as RFC 9457 describes it.",
        sometimes=("fields", "now"),
        type=TEXT,
        status=NUMBER,
        code=said(TEXT, "For programs: it stays the same in every language and version."),
        detail=said(TEXT, "For people, in the language of whoever the program is there for."),
        fields={
            "type": "object",
            "additionalProperties": many(TEXT),
            "description": "What is wrong with each part of what was sent, by its name.",
        },
        now={
            "type": "object",
            "description": "With the code `changed_since`: what these parts are now, by the same names.",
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
        tags=many(TEXT, "The codes of other stickers on it."),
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
FILE_KINDS = {"type": "string", "enum": ["receipt", "rules", "warranty", "value", "other"]}
FILE = named(
    "File",
    thing(
        "Something that someone keeps with a thing, such as its receipt. The address wants the same token as "
        "everything else.",
        id=NUMBER,
        title=said(TEXT, "The name it came with."),
        what=said(TEXT, "`receipt`, `rules`, `warranty`, `value` (an appraisal or certificate) or `other`."),
        kind=said(TEXT, "Its ending, such as `pdf`."),
        size=said(NUMBER, "In bytes."),
        shared=said(YES, "Whether everyone who sees the thing sees it. Otherwise only its owner and the collection's "
                         "managers do."),
        address=TEXT,
        added_at=MOMENT,
    ),
)  # fmt: skip
ADDED = {"type": "object", "additionalProperties": {"type": "object"}}  # what plugins say, by the name of each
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
        contents=many(NUMBER, "For a box set: the things in it, each of which is a thing of its own."),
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
        files=many(FILE, "Those that you may see."),
        spine=maybe(thing(address=TEXT, ratio=said(MONEY, "Its width divided by its height."))),
        keywords=many(TEXT, "What was recognized in its pictures."),
        source=maybe(thing(key=TEXT, name=TEXT, id=TEXT, url=TEXT), "Where its details came from."),
        added_at=MOMENT,
        added_by=maybe(PERSON),
        changed_at=MOMENT,
        can=thing(
            change=YES,
            move=YES,
            place=said(YES, "Say where it is, with `/items/{pk}/place`."),
            lend=said(YES, "Note that someone borrows it, with `/items/{pk}/lend`. False while every copy is out."),
            ask=said(YES, "Ask to borrow it, with `/items/{pk}/ask`."),
        ),
        page=said(TEXT, "Its page for people, on this server."),
        version=said(TEXT, "Another one as soon as anything above is different for you."),
        plugins=said(
            ADDED,
            "What plugins add to its page, by the name of each. What is in there is up to the plugin. It isn't part of "
            "the `version`, since it can change with the day.",
        ),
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
        plugins=said(ADDED, "What plugins add to the first page, by the name of each."),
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

LOAN = named(
    "Loan",
    thing(
        "A thing that someone else has for a while.",
        sometimes=("note",),
        id=NUMBER,
        item=maybe(NUMBER, "The thing, or null when you have it from someone whose collection you can't open."),
        title=TEXT,
        owner=maybe(PERSON, "Whose it is, or null when it is everyone's who shares the collection."),
        borrower=maybe(PERSON, "Who has it, when that is someone with an account here."),
        name=said(TEXT, "Who has it otherwise."),
        copies=NUMBER,
        lent_on=DAY,
        due_on=maybe(DAY),
        returned_on=maybe(DAY, "Null while it is out."),
        days_late=NUMBER,
        note=said(TEXT, "Only there for who keeps track of the loan. The borrower doesn't see it."),
    ),
)
BORROW_REQUEST = named(
    "BorrowRequest",
    thing(
        "Someone asks to borrow a thing.",
        id=NUMBER,
        item=NUMBER,
        title=TEXT,
        person=said(PERSON, "Who asks."),
        message=TEXT,
        asked_at=MOMENT,
        answer=maybe({"type": "string"}, "`yes` or `no`, or null while it waits."),
        answered_by=maybe(PERSON),
        reply=TEXT,
    ),
)
LOANS = thing(
    lent=many(LOAN, "What you keep track of and others have now."),
    borrowed=many(LOAN, "What you have from others."),
    asked_of_you=many(BORROW_REQUEST, "What waits for your answer."),
    asked_by_you=many(BORROW_REQUEST, "What you asked for, until you put the answer away."),
)

ROLE_IN_LIST = said(TEXT, "What you may do: `owner`, `add` (put things in, and take out what you put in) or `look`.")
LIST = named(
    "List",
    thing(
        "Things that someone put together, from any collection. A tag is a list too.",
        sometimes=("shared_with", "has_public_link"),
        id=NUMBER,
        name=TEXT,
        note=TEXT,
        color=said(TEXT, "The name of the colour of its wall."),
        favorites=said(YES, "Whether it is the one that the heart on a thing fills."),
        owner=PERSON,
        role=ROLE_IN_LIST,
        things=said(NUMBER, "How many of the things in it you can see."),
        shared_with=many(TEXT, "The people and groups who see it. Only there for its owner."),
        has_public_link=said(YES, "Only there for its owner."),
        created_at=MOMENT,
        page=said(TEXT, "Its page for people, on this server."),
    ),
)
COVER = thing(address=TEXT, medium=TEXT, small=TEXT)
LISTED = named(
    "Listed",
    thing(
        "A thing in a list. Fetch the whole of it with `/items?ids=`, unless `only_here` is true: then you can't open "
        "its collection, and this is all there is.",
        item=NUMBER,
        type=said(TEXT, "The key of its type."),
        title=TEXT,
        maker=TEXT,
        year=maybe(NUMBER),
        cover=maybe(COVER),
        added_by=PERSON,
        only_here=YES,
        can_take_out=YES,
        page=TEXT,
    ),
)

WISH_LIST = named(
    "WishList",
    thing(
        "What someone would like to have. Nothing in it counts as owned.",
        sometimes=("shared_with", "has_public_link"),
        id=NUMBER,
        name=TEXT,
        note=TEXT,
        color=said(TEXT, "The name of the colour of its wall."),
        owner=PERSON,
        gifts=said(YES, "Whether others can mark what they will give. Its owner is never told what is marked."),
        wishes=said(NUMBER, "How many things are on it."),
        shared_with=many(TEXT, "The people and groups who see it. Only there for its owner."),
        has_public_link=said(YES, "Only there for its owner."),
        created_at=MOMENT,
        page=said(TEXT, "Its page for people, on this server."),
    ),
)
WISH_LINK = named(
    "WishLink",
    thing(
        "Where to buy it.",
        id=NUMBER,
        name=said(TEXT, "Of the shop."),
        url=TEXT,
        price=maybe(MONEY),
        currency=maybe(TEXT, "What the shop says, such as EUR, or null for a price that someone typed in the server's "
                             "currency."),
        priced_at=maybe(MOMENT),
    ),
)  # fmt: skip
WISH = named(
    "Wish",
    thing(
        sometimes=("gifts",),
        id=NUMBER,
        type=maybe(TEXT, "The key of its type, or null for anything else."),
        title=TEXT,
        maker=TEXT,
        year=maybe(NUMBER),
        identifier=said(TEXT, "Its barcode, ISBN or number."),
        edition=said(TEXT, "Which one it is, in words, so that nobody buys another."),
        copies=said(NUMBER, "How many they would like."),
        note=TEXT,
        most_wanted=YES,
        cover=maybe(COVER),
        links=many(WISH_LINK),
        added_at=MOMENT,
        got_at=maybe(MOMENT, "When its owner said that they have it."),
        gifts=thing(
            "What is marked. Only there for others than the owner, in a list with `gifts`. Never show it to the owner.",
            taken=said(NUMBER, "How many someone will give, you included."),
            left=NUMBER,
            yours=said(NUMBER, "How many of those you marked."),
            others=said(TEXT, "Who else marked some, as far as they gave a name."),
        ),
        page=TEXT,
    ),
)

FOUND = named(
    "Found",
    thing(
        "What a source knows that it may be.",
        found=said(TEXT, "Send this back to add it, or to ask for its editions. It is signed by this server, and works "
                         "for a day."),
        type=maybe(TEXT, "The key of the type that its details are for."),
        title=TEXT,
        maker=TEXT,
        year=maybe(NUMBER),
        identifier=TEXT,
        series=TEXT,
        series_number=TEXT,
        edition=said(TEXT, "Which one it is, in words."),
        details=said({"type": "object"}, "Those that the source gave so far. The rest comes once it is added."),
        picture=maybe(TEXT, "The address of its cover, at the source."),
        source=thing(
            key=TEXT, name=TEXT, url=TEXT, credit=said(TEXT, "Words that the source wants shown beside what it gave."),
        ),
        exact=said(YES, "Found by its own barcode or ISBN."),
        finishes=many(TEXT, "For a card: how it came, such as Foil. Send the right one along as `finish`."),
        is_series=said(YES, "It is a whole series. Ask for its editions, and say which `seasons` it is."),
        has_editions=said(YES, "Only the work is known, not which one. Ask for its editions, or add it like this."),
        how_to_tell=said(TEXT, "What to look for on the thing itself, when it is easily taken for another one."),
        owned=maybe(NUMBER, "The thing in the collection that it is another copy of."),
        others=many(NUMBER, "Some other things that you see, and that are this too."),
    ),
)  # fmt: skip
LOOKUP = named(
    "Lookup",
    thing(
        found=many(FOUND),
        page=NUMBER,
        more=said(YES, "Whether there is likely another page."),
        certain=said(YES, "It is the one that was found, so nobody has to choose."),
        sold_as=said(TEXT, "What a shop calls it, when that is all that the barcode gave. Have someone check."),
        seasons=many(
            thing(number=TEXT, year=maybe(NUMBER)), "For the editions of a series: its seasons. Send some as `seasons`."
        ),
        other_sources=many(thing(key=TEXT, name=TEXT), "More that can be asked, with `source`."),
        problems=many(TEXT, "Sources that couldn't answer, in words."),
    ),
)
BARCODE = named(
    "Barcode",
    thing(
        "What a barcode is on.",
        kinds=many(
            thing(
                found=many(FOUND),
                collections=many(NUMBER, "Where you can add it."),
                certain=said(YES, "It is the first one, and nobody has to choose."),
            ),
            "What it can be, for the types that you have a collection of. Mostly one.",
        ),
        yours=many(NUMBER, "The things with this barcode that you see."),
        sold_as=said(TEXT, "What a shop calls it, or empty."),
        problems=many(TEXT, "Sources that couldn't answer, in words."),
    ),
)


# ---- what is sent


DETAIL = {"type": ["string", "number", "array", "null"], "items": TEXT}
SETTABLE = {
    "title": TEXT,
    "maker": TEXT,
    "year": maybe(NUMBER),
    "identifier": TEXT,
    "amazon": said(TEXT, "The address of its page there."),
    "series": TEXT,
    "series_number": TEXT,
    "details": {
        "type": "object",
        "additionalProperties": DETAIL,
        "description": "By key, as the collection's fields have them. A list takes texts, and null empties one. What "
        "you leave out stays as it is.",
    },
    "owner": maybe(NUMBER, "The number of someone who shares the collection, or null for everyone. Only managers can "
                   "give a thing to someone else."),
    "condition": TEXT,
    "copies": NUMBER,
    "signed": YES,
    "signed_by": TEXT,
    "acquired_on": maybe(DAY),
    "store": TEXT,
    "price": maybe(MONEY),
    "value": maybe(MONEY),
    "valued_on": maybe(DAY, "Today, when you send a value without it."),
    "notes": TEXT,
    "place": maybe(NUMBER, "The number of a place."),
}  # fmt: skip
WAS = "What you last saw in the parts that you send. With it, a part that someone else changed since isn't " \
      "overwritten: the answer is then 409 with the code `changed_since`, and nothing is saved."  # fmt: skip


def some_of(about: str, parts: dict, *, needs=()) -> dict:
    return thing(about, sometimes=set(parts) - set(needs), **parts)


def with_was(parts: dict) -> dict:
    return parts | {"was": some_of(WAS, parts)}


ITEM_CHANGES = named("ItemChanges", some_of("Only what you send changes.", with_was(SETTABLE)))
NEW_ITEM = named(
    "NewItem",
    some_of(
        "What you know of it. It is yours, or everyone's in a collection that belongs to everyone, unless you say "
        "otherwise.",
        SETTABLE | {"box": said(NUMBER, "The box set in this collection that it is in. It is then where the box is.")},
        needs=["title"],
    ),
)
REMOVAL_PARTS = {
    "why": {"type": "string", "enum": ["bin", "sold", "given", "lost"]},
    "copies": said(NUMBER, "How many of them. All of them, unless you say otherwise."),
    "on": maybe(DAY, "When. Today, unless you say otherwise."),
    "to": said(TEXT, "Who has it now."),
    "got": maybe(MONEY, "What you got for it."),
    "keep_contents": said(YES, "For a box set: keep what is in it, each on its own."),
    "along": said(YES, "Whether what goes with it goes too, such as the expansions of a game."),
}
REMOVAL = named("Removal", some_of("What happened to it.", REMOVAL_PARTS, needs=["why"]))
MOVE = thing(
    sometimes=("along",),
    collection=said(NUMBER, "Another one of the same type, where you can add things."),
    along=said(YES, "Whether what goes with it moves too."),
)
NOTED = {
    "status": said(TEXT, "One of the type's `statuses`, or empty."),
    "rating": maybe(MONEY, "From 0 to 5."),
    "review": TEXT,
    "pages_read": maybe(NUMBER),
    "seconds_heard": maybe(NUMBER),
    "started": maybe(DAY, "Of the last time. A new one begins when you start again after finishing."),
    "finished": maybe(DAY),
}
YOURS = named("YoursChanges", some_of("Only what you send changes. Nobody else sees it.", with_was(NOTED)))
PICTURE_SENT = some_of(
    "A form, as a browser sends one with a file.",
    {
        "picture": said({"type": "string", "format": "binary"}, "JPEG, PNG, WebP and the like, up to 12 MB."),
        "caption": TEXT,
        "cover": said({"type": "string", "enum": ["true", "false"]}, "Whether it becomes the cover. The first one "
                      "always does."),
    },
    needs=["picture"],
)  # fmt: skip
PICTURE_CHANGE = thing(cover=said({"type": "boolean", "enum": [True]}, "Makes it the cover."))
PLACED = {
    "name": TEXT,
    "note": TEXT,
    "inside": maybe(NUMBER, "The place that it is in, or null for none."),
    "family": maybe(NUMBER, "The family that sees it, or null for only you. Inside another place it is whoever sees "
                    "that one."),
}  # fmt: skip
NEW_PLACE = named("NewPlace", some_of("A place to keep things in.", PLACED, needs=["name"]))
PLACE_CHANGES = named("PlaceChanges", some_of("Only what you send changes.", with_was(PLACED)))
LENT = {
    "borrower": maybe(NUMBER, "The number of someone with an account, from `/loans/people`."),
    "name": said(TEXT, "Or the name of someone without one."),
    "copies": said(NUMBER, "One, unless you say otherwise. Only for a thing with several."),
    "lent_on": said(DAY, "Today, unless you say otherwise."),
    "due_on": maybe(DAY, "When it should be back, or null when there is no hurry."),
    "note": TEXT,
}
NEW_LOAN = named(
    "NewLoan",
    some_of(
        "Who borrows it, with `borrower` or `name`.",
        LENT | {"along": many(NUMBER, "What goes along with it, such as expansions of a game. Each is a loan of its "
                              "own.")},
    ),
)  # fmt: skip
LOAN_CHANGES = named(
    "LoanChanges",
    some_of(
        "Only what you send changes.",
        with_was(LENT | {"returned_on": maybe(DAY, "For one that is back: when, or null when it is still out.")}),
    ),
)
ANSWER = named(
    "Answer",
    thing(
        sometimes=("due_on", "message"),
        lend=said(YES, "Yes notes that they have it from today."),
        due_on=maybe(DAY, "When it should be back."),
        message=said(TEXT, "They see this."),
    ),
)
NAMED_LIST = {"name": TEXT, "note": TEXT, "color": TEXT}
NEW_LIST = named("NewList", some_of("Nobody but you sees it until you share it on its page.", NAMED_LIST,
                                    needs=["name"]))  # fmt: skip
LIST_CHANGES = named("ListChanges", some_of("Only what you send changes.", with_was(NAMED_LIST)))
NUMBERS = thing(items=many(NUMBER, "The numbers of things that you can see, up to 200."))
WISH_LISTED = NAMED_LIST | {"gifts": said(YES, "Whether others can mark what they will give.")}
NEW_WISH_LIST = named("NewWishList", some_of("Nobody but you sees it until you share it on its page.", WISH_LISTED,
                                             needs=["name"]))  # fmt: skip
WISH_LIST_CHANGES = named("WishListChanges", some_of("Only what you send changes.", with_was(WISH_LISTED)))
WISHED = {
    "title": TEXT,
    "maker": TEXT,
    "type": maybe(TEXT, "The key of a type, so that it can go in a collection later."),
    "year": maybe(NUMBER),
    "identifier": TEXT,
    "copies": NUMBER,
    "note": said(TEXT, "Everyone who sees the list can read this."),
    "most_wanted": YES,
}
LINK = {
    "url": said(TEXT, "The address of a page at a shop."),
    "price": maybe(MONEY, "In the server's currency. Without it, the page is asked for its price."),
}
NEW_WISH = named("NewWish", some_of("What someone would like.", WISHED | {"link": some_of("", LINK, needs=["url"])},
                                    needs=["title"]))  # fmt: skip
WISH_CHANGES = named("WishChanges", some_of("Only what you send changes.", with_was(WISHED)))
NEW_LINK = some_of("", LINK, needs=["url"])
WISH_PICTURE = thing("A form, as a browser sends one with a file.", picture=PICTURE_SENT["properties"]["picture"])
FROM_LOOKUP = named(
    "FromLookup",
    some_of(
        "Something that was looked up. Its cover and the last details come by themselves, a little later.",
        {
            "found": said(TEXT, "As the lookup gave it."),
            "seasons": many(TEXT, "For a series: the numbers of the seasons in the set."),
            "finish": said(TEXT, "For a card: one of its `finishes`."),
            "copies": said(NUMBER, "One, unless you say otherwise."),
            "owner": maybe(NUMBER, "As for a new thing."),
            "place": maybe(NUMBER, "The number of a place."),
            "box": said(NUMBER, "The box set in this collection that it is in."),
            "apart": said(YES, "Make it a thing of its own. Otherwise a card that is there already in this finish is "
                               "only counted."),
        },
        needs=["found"],
    ),
)  # fmt: skip
WISH_FROM_LOOKUP = thing(
    sometimes=("type", "seasons"),
    found=said(TEXT, "As the lookup gave it."),
    seasons=many(TEXT, "For a series: the numbers of its seasons."),
    type=said(TEXT, "The key of its type, as the lookup was for."),
)
MORE_COPIES = thing(copies=said(NUMBER, "How many more there are."))
OTHER_COPY = thing(other=said(NUMBER, "The thing that is counted with this one. It is gone then."))
SPREAD = thing(copies=said(NUMBER, "How many of them."), place=maybe(NUMBER, "Where they go, or null for nowhere."))

FILE_SENT = some_of(
    "A form, as a browser sends one with a file.",
    {
        "file": {"type": "string", "format": "binary"},
        "what": said(FILE_KINDS, "`other`, unless you say otherwise."),
        "shared": said({"type": "string", "enum": ["true", "false"]}, "Whether everyone who sees the thing sees it."),
    },
    needs=["file"],
)
FILE_CHANGE = thing(shared=said(YES, "Whether everyone who sees the thing sees it."))
PLACE_TAG = thing(
    sometimes=("instead",),
    code=said(TEXT, "What the sticker, label or NFC tag says."),
    instead=said(YES, "Take it off what it is on now."),
)
NEW_TAG = named(
    "NewTag",
    some_of(
        "A code names one thing.",
        {
            "code": said(TEXT, "What the sticker, label or NFC tag says. Without it, the thing gets one to print."),
            "instead": said(YES, "Take it off what it is on now."),
            "one": said(YES, "With several copies: set one apart for it. Otherwise it is for all of them, such as on a "
                             "bag of cards."),
        },
    ),
)  # fmt: skip
SEVERAL = many(NUMBER, "The numbers of things that you can see, up to 2000.")
ALIKE = {
    name: SETTABLE[name]
    for name in ("maker", "year", "series", "details", "owner", "condition", "copies", "signed", "signed_by",
                 "acquired_on", "store", "price", "value", "notes", "place")
}  # fmt: skip
SEVERAL_CHANGES = named(
    "SeveralChanges",
    thing(
        "What becomes the same for all of them.",
        sometimes=("set", "add", "take_out", "status"),
        items=SEVERAL,
        set=some_of("What these become. An empty text or null empties one, as with a single thing.", ALIKE),
        add=some_of("What is added to what is there, for lists and notes.",
                    {"notes": TEXT, "details": ALIKE["details"]}),
        take_out=some_of("What is taken out of lists.", {"details": ALIKE["details"]}),
        status=said(TEXT, "How far you are with them: one of the type's `statuses`, or empty. Only you see it."),
    ),
)  # fmt: skip
SEVERAL_MOVE = thing(items=SEVERAL, collection=said(NUMBER, "Another one of the same type, where you can add things."))
SEVERAL_REMOVAL = some_of(
    "What happened to them.",
    {"items": SEVERAL} | {name: REMOVAL_PARTS[name] for name in ("why", "on", "to")},
    needs=["items", "why"],
)
COLLECTED = {
    "name": TEXT,
    "color": said(TEXT, "The name of the colour of its wall."),
}
NEW_COLLECTION = named(
    "NewCollection",
    some_of("What you collect.", COLLECTED | {"type": said(TEXT, "The key of a type that is `offered`. It can't be "
                                                                 "changed later.")}, needs=["name", "type"]),
)  # fmt: skip
COLLECTION_CHANGES = named(
    "CollectionChanges",
    some_of("Only what you send changes.",
            with_was(COLLECTED | {"belongs_to_everyone": said(YES, "Whether things in it are everyone's, unless they "
                                                                   "have someone's name on them.")})),
)  # fmt: skip

CHANGE = {
    "says": said(TEXT, "What happened, in words, for whoever the program is there for."),
    "change": maybe(NUMBER, "Send this to `/changes/{pk}/undo` to undo it. Null when nothing changed, or it can't be."),
}
DONE = named("Done", thing(**CHANGE))
PLACE_DONE = named("PlaceDone", thing(place=PLACE, **CHANGE))
ITEM_DONE = named("ItemDone", thing(item=ITEM, **CHANGE))
FILE_DONE = named("FileDone", thing(item=ITEM, file=said(NUMBER, "The number of the file."), **CHANGE))
TAG_DONE = named("TagDone", thing(item=ITEM, code=said(TEXT, "The code that it has now."), **CHANGE))
TAGGED = thing(code=TEXT, items=many(NUMBER), places=many(NUMBER))
COLLECTION_DONE = named("CollectionDone", thing(collection=COLLECTION, **CHANGE))
SEVERAL_DONE = named("SeveralDone", thing(changed=said(NUMBER, "How many things are different now."), **CHANGE))
PICTURE_DONE = named("PictureDone", thing(item=ITEM, picture=said(TEXT, "The name of the picture."), **CHANGE))
REMOVED = named("Removed", thing(removed=said(NUMBER, "The thing that is gone. That is another number than you "
                                             "sent when some copies stay."), **CHANGE))  # fmt: skip
LOAN_DONE = named("LoanDone", thing(loan=LOAN, **CHANGE))
LIST_DONE = named("ListDone", thing(list=LIST, **CHANGE))
WISH_LIST_DONE = named("WishListDone", thing(list=WISH_LIST, **CHANGE))
WISH_DONE = named("WishDone", thing(wish=WISH, **CHANGE))
WISH_GOT = thing(item=maybe(NUMBER, "What it is in the collection now, or null when it went in none."), **CHANGE)
