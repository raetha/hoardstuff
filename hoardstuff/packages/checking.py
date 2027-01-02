"""Whether a package can be used, and if not, why in plain words.

The same check is done for the packages that come with HoardStuff, for one that someone uploads, and for what is offered
to the marketplace. So it needs nothing but Python, and people who make a package can run it themselves:

    python -m hoardstuff.packages path/to/collections/books

A package describes a type and holds no code. What isn't known here is refused, so that a mistake in a name is found
at once, and a later version can give it a meaning. The guide for makers is in the marketplace's repository."""

import json
import re
from dataclasses import fields
from gettext import c2py
from pathlib import Path

from hoardstuff.colors import READABLE, contrast
from hoardstuff.inventory.features import SHAPES, Features

from . import code, for_plugins, icons, plugin_checking, service_checking
from .parts import is_number, text, texts

FORMAT = 1  # raised when a package written for the one before would no longer be understood
LARGEST = 256 * 1024  # bytes of one file
MOST_FIELDS = 60
SECTIONS = {
    "collections": "collection.json",
    "themes": "theme.json",
    "features": "plugin.json",
    "services": "service.json",
}  # the folder of each kind of package, and its file

RELEASE = re.compile(r"\d{1,4}\.\d{1,4}\.\d{1,4}", re.ASCII)
VERSION = re.compile(rf"{RELEASE.pattern}(?:-dev\.\d{{1,12}})?", re.ASCII)  # or one made for testing: releasing.py
TAKEN = ("lists", "wish-lists", "loans")  # by features of HoardStuff's own: hoardstuff/extras
PACKAGE = re.compile(r"[a-z][a-z0-9]*(-[a-z0-9]+)*", re.ASCII)
KEY = re.compile(r"[a-z][a-z0-9_]*", re.ASCII)
LANGUAGE = re.compile(r"[a-z]{2,3}(-[a-z]{2,8})?", re.ASCII)

# As CollectionType has them: tests/test_packages.py compares.
SHAPE = ("book", "case", "sleeve", "box", *SHAPES)
VIEW = ("shelf", "covers", "album", "list")
KIND = ("text", "long", "number", "choice", "date", "list")

# What every package can say: the first HoardStuff it works with, and what is new in this version.
ABOUT_IT = ("hoardstuff", "changes")
# What there can be at the top of a collection.json: the longest text, or another kind of value.
WORDS = {"name": 60, "about": 200, "one": 60, "noun": 30, "maker": 30, "additions": 40}
NEEDED = ("format", "package", "version", "name", "about", "one", "counted", "noun", "shape", "fields")
KNOWN = {
    *NEEDED,
    *WORDS,
    "view",
    "sections",
    "lookup",
    "signable",
    "features",
    "plugins",
    "statistics",
    "asks",
    "called",
    "schema",
    "shop_words",
    "shops",
    "sold_as",
    "looks_like",
}
# What a field can say beside its key, label and kind.
TICKS = ("work", "filter", "pick", "private", "report", "spans", "subject")
OF_KIND = {
    "options": ("choice",),
    "filter": ("choice",),
    "unit": ("number",),
    "upto": ("number",),
    "spans": ("list",),
    "subject": ("text", "list", "choice"),
}
IN_FIELD = {"called", "key", "label", "kind", "hint", "unit", "options", "only", "column", "upto", *TICKS}
CHOICES = {  # of a feature that is one of some words
    "progress": ("read", "watched", "played", "played through"),
    "editions": ("printings", "covers"),
    "uncounted": ("past the set", "no pieces", "not albums"),
    "named_by_title": ("always", "titled", "never"),
    "numbered": ("number", "set and number"),
}
# How things without a source of their own are looked up. Many types share these, so nothing is said about them all.
GENERAL = ("none", "barcode")
IN_ITS_NAME = ("features", "asks", "called", "schema", "shops", "shop_words", "sold_as", "looks_like", "plugins")
SEARCHED = ("title", "maker", "publisher", "number", "year")
# What everything has beside its details, as it can be a column in a list that someone brings in.
COMMON = (
    "title", "maker", "year", "identifier", "series", "series_number", "amazon", "group", "copies", "location",
    "acquired_on", "store", "price", "value", "valued_on", "notes", "tags", "rating", "review",
)  # fmt: skip
IN_SHOP = {"name", "url", "by_country", "only"}
COUNTRIES = ("com", "co.uk", "ca", "com.au", "de", "fr", "it", "es", "nl", "pl", "ie", "at", "ch", "se", "co.jp")
SEARCH = re.compile(r"https://[a-z0-9-]+(\.[a-z0-9-]+)+/[A-Za-z0-9/._?=&%+~#-]*\{q\}[A-Za-z0-9/._?=&%+~#-]*")
FOUND = ("title", "maker", "year", "number", "within")
BY_SHAPE = {name for shape in SHAPES.values() for name in shape}  # a package doesn't say these itself


# The colours of a theme, for light and for dark, as app.css uses them. Then what stands on what: words, and lines and
# shapes that mean something.
COLORS = (
    "bg", "panel", "ink", "soft", "line", "field", "accent", "on-accent", "bad", "on-bad", "bar", "on-bar", "bar-mark",
    "chart", "chart-hot", "show", "show-board", "on-show",
)  # fmt: skip
READ = (
    ("ink", "bg"), ("ink", "panel"), ("soft", "bg"), ("soft", "panel"), ("bad", "bg"), ("bad", "panel"),
    ("on-bad", "bad"), ("on-accent", "accent"), ("on-bar", "bar"), ("on-show", "show"),
)  # fmt: skip
SEEN = (("field", "bg"), ("bar-mark", "bar"), ("chart", "bg"), ("chart-hot", "bg"))


class Problems(ValueError):
    """Everything that is wrong with a package, each in a sentence."""

    def __init__(self, found: list[str]):
        super().__init__("\n".join(found))
        self.found = found


def _once(pairs):
    """A name that is there twice would silently win from the first."""
    found = {}
    for name, value in pairs:
        if name in found:
            raise ValueError(f"“{name[:40]}” is in there twice")
        found[name] = value
    return found


def _refuse(value: str):
    raise ValueError(f"{value} isn't a number")


def read(path: Path):
    """The JSON in a file."""
    if path.stat().st_size > LARGEST:
        raise Problems([f"{path.name} is larger than {LARGEST // 1024} KB."])
    try:
        return json.loads(path.read_text("utf-8"), object_pairs_hook=_once, parse_constant=_refuse)
    except (ValueError, RecursionError) as exc:
        raise Problems([f"{path.name} can't be read: {exc}."]) from exc


def _counted(value) -> bool:
    return isinstance(value, list) and 1 <= len(value) <= 6 and all(not text(one, 80) and "{n}" in one for one in value)


def _field(spec, number: int) -> list[str]:
    if not isinstance(spec, dict):
        return [f"Field {number} has to be between braces."]
    key = spec.get("key")
    called = f"The field “{key}”" if isinstance(key, str) else f"Field {number}"
    found = [f"{called} has “{name}”, which isn't known." for name in sorted(spec.keys() - IN_FIELD)]
    if not isinstance(key, str) or not KEY.fullmatch(key) or len(key) > 40:
        found.append(f"{called} needs a key of small letters, digits and _, that starts with a letter.")
    for name, longest in (("label", 60), ("hint", 200), ("unit", 20)):
        if (name in spec or name == "label") and (wrong := text(spec.get(name), longest)):
            found.append(f"{called}: “{name}” {wrong}.")
    kind = spec.get("kind")
    if kind not in KIND:
        return [*found, f"{called} needs a kind: {', '.join(KIND)}."]
    for name in TICKS:
        if name in spec and spec[name] is not True:
            found.append(f"{called}: “{name}” can only be true. Leave it out otherwise.")
    for name, kinds in OF_KIND.items():
        if name in spec and kind not in kinds:
            found.append(f"{called}: “{name}” is only for a field of the kind {', '.join(kinds)}.")
    if "column" in spec and spec["column"] is not True and text(spec["column"], 40):
        found.append(f"{called}: “column” is true, or a shorter name for above the column.")
    for name in ("options", "only", "called"):
        values = spec.get(name, ["-"])
        if not texts(values):
            found.append(f"{called}: “{name}” has to be a list of short texts.")
        elif len(set(values)) < len(values):
            found.append(f"{called}: “{name}” has something in it twice.")
    if kind == "choice" and "options" not in spec:
        found.append(f"{called} is a choice, so it needs options.")
    return found


def _fields(specs) -> list[str]:
    if not isinstance(specs, list) or len(specs) > MOST_FIELDS:
        return [f"“fields” has to be a list of at most {MOST_FIELDS}."]
    found = [problem for number, spec in enumerate(specs, 1) for problem in _field(spec, number)]
    if found:
        return found
    by_key = {spec["key"]: spec for spec in specs}
    if len(by_key) < len(specs):
        return ["Two fields have the same key."]
    formats = by_key.get("format", {}).get("options", [])
    for key, spec in by_key.items():
        if "only" in spec and not set(spec["only"]) <= set(formats):
            found.append(f"The field “{key}” has “only” with something that isn't an option of the field “format”.")
        if (
            "upto" in spec
            and by_key.get(spec["upto"] if isinstance(spec["upto"], str) else "", {}).get("kind") != "number"
        ):
            found.append(f"The field “{key}” goes up to one that isn't a number in this package.")
    return found


def _features(given) -> list[str]:
    if not isinstance(given, dict):
        return ["“features” has to be between braces."]
    known, found = {one.name: one.default for one in fields(Features) if one.name not in BY_SHAPE}, []
    for name, value in given.items():
        if name not in known:
            found.append(f"There is no feature “{name}”.")
        elif name in CHOICES:
            if value not in CHOICES[name]:
                found.append(f"The feature “{name}” is one of: {', '.join(CHOICES[name])}.")
        elif name == "found_by":
            if (
                not isinstance(value, dict)
                or not value
                or not set(value) <= set(SEARCHED)
                or any(v not in FOUND for v in value.values())
            ):
                found.append(
                    f"“found_by” says for each of {', '.join(SEARCHED)} which of {', '.join(FOUND)} goes in it."
                )
        elif isinstance(known[name], bool):
            if not isinstance(value, bool):
                found.append(f"The feature “{name}” is true or false.")
        elif wrong := text(value, 40):
            found.append(f"The feature “{name}” {wrong}.")
    return found


def _names(entry, words: tuple[str, ...], known: set[str], what: str) -> list[str]:
    """What is wrong with the names and the texts of a part of the statistics."""
    found = [f"{what} has “{name}”, which isn't known." for name in sorted(entry.keys() - known - set(words))]
    return found + [f"{what}: “{name}” {wrong}." for name in words if (wrong := text(entry.get(name), 60))]


def _fact(fact, numbers: set[str]) -> list[str]:
    if not isinstance(fact, dict) or fact.get("sum") not in tuple(numbers):
        return ["Each of the “facts” needs a “sum”: the key of a number that isn't private."]
    what = f"The sum of “{fact['sum']}”"
    words = ("label", "largest", "says", *(["paid"] if "paid" in fact else []))
    found = _names(fact, words, {"sum", "per", "copies"}, what)
    if not found and "{n}" not in fact["says"]:
        found.append(f"{what}: “says” has to have {{n}} in it.")
    if "per" in fact and not is_number(fact["per"], 2, 1_000_000):
        found.append(f"{what}: “per” has to be a whole number from 2 up.")
    if "copies" in fact and fact["copies"] is not True:
        found.append(f"{what}: “copies” can only be true. Leave it out otherwise.")
    return found


def _chart(chart, numbers: set[str], ways: set[str]) -> list[str]:
    kinds = {"count", "add", "spread", "years"} & chart.keys() if isinstance(chart, dict) else ()
    if len(kinds) != 1:
        return ["Each of the “charts” is one of: count, add, spread, years."]
    kind = min(kinds)
    what, numbers, ways = f"The chart with “{kind}”", tuple(numbers), tuple(ways)
    if kind == "years":
        return _names(chart, ("years",), set(), what)
    if kind == "count":
        found = _names(chart, ("label",) if "label" in chart else (), {"count", "most", "singles"}, what)
        if chart["count"] not in ways:
            found.append(f"{what} is about one of: {', '.join(sorted(ways))}.")
        if "most" in chart and not is_number(chart["most"], 1, 30):
            found.append(f"{what}: “most” has to be a whole number up to 30.")
        if "singles" in chart and chart["singles"] is not True:
            found.append(f"{what}: “singles” can only be true. Leave it out otherwise.")
        return found
    found = _names(chart, ("label",), {kind, "by" if kind == "add" else "from"}, what)
    if chart[kind] not in numbers:
        found.append(f"{what} needs the key of a number that isn't private.")
    if kind == "add" and chart.get("by") not in ways:
        found.append(f"{what}: “by” is one of: {', '.join(sorted(ways))}.")
    if kind == "spread":
        starts = chart.get("from")
        right = isinstance(starts, list) and 2 <= len(starts) <= 15 and all(is_number(n, 1, 10**9) for n in starts)
        if not right or sorted(set(starts)) != starts:
            found.append(f"{what}: “from” has to be 2 to 15 whole numbers, each higher than the one before.")
    return found


def _statistics(given, specs) -> list[str]:
    if not isinstance(given, dict) or not given.keys() <= {"facts", "charts"}:
        return ["“statistics” can have “facts” and “charts”."]
    facts, charts = given.get("facts", []), given.get("charts", [])
    if not all(isinstance(those, list) and len(those) <= 12 for those in (facts, charts)):
        return ["“facts” and “charts” have to be lists of at most 12."]
    told = [spec for spec in specs if "private" not in spec]
    numbers = {spec["key"] for spec in told if spec["kind"] == "number"}
    ways = {
        f"data.{spec['key']}" for spec in told if spec["kind"] in ("text", "choice", "list") and "spans" not in spec
    }
    found = [wrong for fact in facts for wrong in _fact(fact, numbers)]
    return found + [wrong for chart in charts for wrong in _chart(chart, numbers, ways | {"maker", "series", "decade"})]


def _named(given, known: tuple[str, ...], pattern: str, what: str) -> list[str]:
    """What is wrong with a table that gives something a name."""
    if not isinstance(given, dict) or not given.keys() <= set(known):
        return [f"{what} can have: {', '.join(known)}."]
    right = all(isinstance(value, str) and re.fullmatch(pattern, value) for value in given.values())
    return [] if right else [f"{what} has a name that can't be one."]


def _shop(shop, ways: tuple[str, ...]) -> list[str]:
    if not isinstance(shop, dict) or text(shop.get("name"), 40):
        return ["Each of the “shops” needs a name."]
    what = f"The shop {shop['name']}"
    found = [f"{what} has “{name}”, which isn't known." for name in sorted(shop.keys() - IN_SHOP)]
    if ("url" in shop) == ("by_country" in shop):
        return [*found, f"{what} needs either “url” or “by_country”."]
    addresses = shop.get("by_country", {"com": shop.get("url")})
    if not isinstance(addresses, dict) or not addresses or not set(addresses) <= set(COUNTRIES):
        return [*found, f"{what}: “by_country” has addresses for some of: {', '.join(COUNTRIES)}."]
    if not all(isinstance(one, str) and SEARCH.fullmatch(one) for one in addresses.values()):
        found.append(f"{what}: an address starts with https:// and has {{q}} once, after the name of the site.")
    only = shop.get("only", {})
    if not isinstance(only, dict) or not set(only) <= set(ways):
        found.append(f"{what}: “only” is about one of: {', '.join(ways)}.")
    elif any(
        not isinstance(those, list) or not those or any(text(one, 100) for one in those) for those in only.values()
    ):
        found.append(f"{what}: “only” has to give a list of short texts.")
    return found


def _elsewhere(spec) -> list[str]:
    """What is wrong with what a package says about searches, imports, exports and shops."""
    known = [field["key"] for field in spec["fields"]]
    open_to_all = tuple(f"data.{field['key']}" for field in spec["fields"] if "private" not in field)
    found = []
    if "asks" in spec:
        found += _named(spec["asks"], SEARCHED, r"[^\x00-\x1f]{1,40}", "“asks”")
    if "called" in spec:
        called = spec["called"]
        if not isinstance(called, dict) or not called.keys() <= set(COMMON):
            found.append(f"“called” can have: {', '.join(COMMON)}.")
        elif any(
            not isinstance(names, list) or not names or any(text(one, 60) for one in names) for names in called.values()
        ):
            found.append("“called” has to give a list of short texts for each.")
    if "schema" in spec:
        schema = spec["schema"]
        if not isinstance(schema, dict) or schema.keys() != {"types", "names"} or not isinstance(schema["types"], list):
            found.append("“schema” has to have “types”, which is a list, and “names”.")
        else:
            words = {str(at): one for at, one in enumerate(schema["types"])}
            found += _named(words, tuple(words), r"[A-Z][A-Za-z]{1,40}", "“types” in “schema”")
            found += _named(schema["names"], (*COMMON, *known), r"[a-z][A-Za-z]{1,40}", "“names” in “schema”")
    ways = ("maker", "title", *open_to_all)
    if "shop_words" in spec:
        words = spec["shop_words"]
        if not isinstance(words, list) or not words or any(one not in ways for one in words):
            found.append(f"“shop_words” is a list of some of: {', '.join(ways)}.")
    if "sold_as" in spec:
        sold = spec["sold_as"]
        if not isinstance(sold, dict) or not sold or not sold.keys() <= {"categories", "words"}:
            found.append("“sold_as” has “categories”, “words” or both.")
        elif not all(texts(names) for names in sold.values()):
            found.append("“sold_as” has to give a list of short texts for each.")
    if "looks_like" in spec and not texts(spec["looks_like"]):
        found.append("“looks_like” has to be a list of short texts.")
    shops = spec.get("shops", [])
    if not isinstance(shops, list) or len(shops) > 8:
        return [*found, "“shops” has to be a list of at most 8."]
    return found + [wrong for shop in shops for wrong in _shop(shop, open_to_all)]


def _of_every(spec, needed: tuple[str, ...], known: set[str]) -> list[str]:
    """What is wrong with the names in a package, and with what every kind of package says."""
    if not isinstance(spec, dict):
        return ["The file has to be between braces."]
    if spec.get("format") != FORMAT or isinstance(spec.get("format"), bool):
        return [f"“format” has to be {FORMAT}, the only one that this version of HoardStuff knows."]
    found = [f"“{name}” is missing." for name in needed if name not in spec]
    found += [f"“{name}” isn't known." for name in sorted(spec.keys() - known - {*ABOUT_IT})]
    for name, longest in (WORDS | {"changes": 500}).items():
        if name in spec and (wrong := text(spec[name], longest)):
            found.append(f"“{name}” {wrong}.")
    if found:
        return found
    if not isinstance(spec["package"], str) or not PACKAGE.fullmatch(spec["package"]) or len(spec["package"]) > 60:
        found.append("“package” has to be of small letters, digits and dashes, and start with a letter.")
    elif spec["package"] in TAKEN:
        found.append(f"“{spec['package']}” is the name of a feature that HoardStuff has itself.")
    if not isinstance(spec["version"], str) or not VERSION.fullmatch(spec["version"]):
        found.append("“version” has to be three numbers, such as 1.0.0.")
    if "hoardstuff" in spec and (not isinstance(spec["hoardstuff"], str) or not RELEASE.fullmatch(spec["hoardstuff"])):
        found.append("“hoardstuff” has to be the first version of HoardStuff that it works with, such as 1.2.0.")
    return found


def unreadable(
    colors: dict[str, str], words: float = READABLE, shapes: float = 3
) -> list[tuple[str, str, float, float]]:
    """Which colours can't be told from what they stand on: both, how strong the contrast is, and what it takes."""
    pairs = [(pair, words) for pair in READ] + [(pair, shapes) for pair in SEEN]
    found = [(front, back, contrast(colors[front], colors[back]), least) for (front, back), least in pairs]
    return [one for one in found if one[2] < one[3]]


def theme_problems(spec) -> list[str]:
    """What is wrong with what a theme.json says."""
    needed = ("format", "package", "version", "name", "about", "light", "dark")
    if found := _of_every(spec, needed, set(needed)):
        return found
    for mode in ("light", "dark"):
        colors = spec[mode]
        if not isinstance(colors, dict) or set(colors) != set(COLORS):
            found.append(f"“{mode}” has to have each of these colours, and no others: {', '.join(COLORS)}.")
        elif any(not isinstance(one, str) or not re.fullmatch(r"#[0-9a-f]{6}", one) for one in colors.values()):
            found.append(f"“{mode}”: a colour looks like #1f1428, in small letters.")
        else:
            found += [
                f"“{mode}”: {front} on {back} is hard to read. Its contrast is {has:.1f}, and it takes {least:g}."
                for front, back, has, least in unreadable(colors)
            ]
    return found


def plugin_problems(spec) -> list[str]:
    """What is wrong with what a plugin.json says. Its code is for code.py."""
    needed = ("format", "package", "version", "name", "about")
    allowed = {*needed, "permissions", "keeps", "scripts", "fetches", "sees", "shows", "jobs", "learns", "websites"}
    return _of_every(spec, needed, allowed) or plugin_checking.problems(spec)


def service_problems(spec) -> list[str]:
    """What is wrong with what a service.json says. Its code is for code.py."""
    return _of_every(spec, service_checking.NEEDED, {*service_checking.NEEDED}) or service_checking.problems(spec)


def problems(spec) -> list[str]:
    """What is wrong with what a collection.json says."""
    if found := _of_every(spec, NEEDED, KNOWN):
        return found
    if not _counted(spec["counted"]) or len(spec["counted"]) != 2:
        found.append("“counted” has to be two texts with {n} in them, for one and for more.")
    if spec["shape"] not in SHAPE:
        found.append(f"“shape” is one of: {', '.join(SHAPE)}.")
    if "view" in spec and spec["view"] not in VIEW:
        found.append(f"“view” is one of: {', '.join(VIEW)}.")
    if "lookup" in spec and (not isinstance(spec["lookup"], str) or not re.fullmatch(r"[a-z]{2,12}", spec["lookup"])):
        found.append("“lookup” has to be 2 to 12 small letters.")
    elif spec.get("lookup", "none") in GENERAL and (given := [name for name in IN_ITS_NAME if name in spec]):
        found.append(f"“{given[0]}” needs a “lookup” with a name of its own, such as teapots.")
    if "signable" in spec and spec["signable"] is not True:
        found.append("“signable” can only be true. Leave it out otherwise.")
    found += for_plugins.problems(spec.get("plugins", {}))
    found += _features(spec.get("features", {})) + (wrong := _fields(spec["fields"]))
    if not wrong:
        found += _elsewhere(spec)
    if "statistics" in spec and not wrong:
        found += _statistics(spec["statistics"], spec["fields"])
    if "sections" in spec and not wrong:
        open_to_all = [
            f"data.{f['key']}" for f in spec["fields"] if f["kind"] in ("text", "choice") and "private" not in f
        ]
        if spec["sections"] not in ("maker", "series", *open_to_all):
            found.append("“sections” is maker, series, or data. and the key of a text or choice that isn't private.")
    return found


def subtype_problems(spec) -> list[str]:
    """What is wrong with a package that adds to a type, such as Magic to card games."""
    needed = ("format", "package", "version", "name", "about", "of", "is")
    more = {"fields", "choices", "statistics", "plugins", "services"}
    if found := _of_every(spec, needed, {*needed, *more}):
        return found
    if not isinstance(spec["of"], str) or not PACKAGE.fullmatch(spec["of"]):
        found.append("“of” has to be the package of a type.")
    told_by = spec["is"]
    if not isinstance(told_by, dict) or len(told_by) != 1 or not all(texts(names) for names in told_by.values()):
        found.append("“is” says by one detail which things these are, with a list of the names it has there.")
    elif not re.fullmatch(r"maker|data\.[a-z][a-z0-9_]*", next(iter(told_by))):
        found.append("“is” goes by maker, or data. and the key of a detail of the type.")
    choices = spec.get("choices", {})
    if not isinstance(choices, dict):
        found.append("“choices” has to be between braces.")
        choices = {}
    for key, choice in choices.items():
        options = choice.get("options") if isinstance(choice, dict) else None
        if (
            not isinstance(options, dict)
            or not options
            or not choice.keys() <= {"options", "hint"}
            or not texts([*options])
        ):
            found.append(f"The choices of “{key}” need “options”, each with how to tell it or an empty text.")
        elif any(text(hint, 300, empty=True) for hint in [*options.values(), choice.get("hint", "")]):
            found.append(f"The choices of “{key}”: how to tell one is a text of at most 300 letters.")
    services = spec.get("services", {})
    if not isinstance(services, dict) or any(
        text(one, 60) or not re.fullmatch("[a-z0-9-]+", one) for one in services.values()
    ):
        found.append("“services” says what each calls these, in small letters, digits and dashes.")
    found += for_plugins.problems(spec.get("plugins", {}))
    return found + _fields(spec.get("fields", []))


def beside_its_type(spec: dict, of: dict | None) -> list[str]:
    """What is wrong with a subtype, now that its type is known."""
    if not of:
        return [f"The type “{spec['of']}” isn't there."]
    if "of" in of:
        return ["It belongs to one that belongs to another itself. There is only one level."]
    known = {field["key"]: field for field in of["fields"]}
    found = [
        f"The field “{field['key']}” is there already in {of['name']}."
        for field in spec.get("fields", ())
        if field["key"] in known
    ]
    for key in spec.get("choices", ()):
        if known.get(key, {}).get("kind") != "choice":
            found.append(f"“{key}” in “choices” isn't a choice in {of['name']}.")
    told_by = next(iter(spec["is"]))
    if told_by != "maker" and told_by.removeprefix("data.") not in known:
        found.append(f"“is” goes by “{told_by}”, which {of['name']} doesn't have.")
    if "statistics" in spec and not found:
        found += _statistics(spec["statistics"], [*of["fields"], *spec.get("fields", ())])
    return found


def words_of(spec: dict) -> set[str]:
    """Everything in a package that a translation can say in another language."""
    found = {spec[name] for name in WORDS if name in spec}
    found |= {value for name, value in spec.get("features", {}).items() if name == "by_maker"}
    found |= set(spec.get("asks", {}).values()) | for_plugins.words_of(spec.get("plugins", {}))
    for choice in spec.get("choices", {}).values():
        found |= {*choice["options"], *choice["options"].values(), choice.get("hint", "")}
    for part in ("facts", "charts"):
        for entry in spec.get("statistics", {}).get(part, ()):
            found |= {entry[name] for name in ("label", "largest", "says", "paid", "years") if name in entry}
    for field in spec.get("fields", ()):
        found |= {field[name] for name in ("label", "hint", "unit", "column") if isinstance(field.get(name), str)}
        found |= set(field.get("options", ()))
    return found - {""}


def _plural(rule, forms: int) -> bool:
    """Whether a rule, as in the header of a .po file, always picks one of the forms."""
    parts = re.fullmatch(
        r"nplurals=([1-6]); plural=([n0-9 ()?:|&=!<>%]{1,300});", rule if isinstance(rule, str) else ""
    )
    try:
        return bool(parts) and int(parts[1]) == forms and all(0 <= c2py(parts[2])(n) < forms for n in range(1000))
    except ValueError, ArithmeticError, RecursionError:
        return False


def in_language(spec: dict, given) -> list[str]:
    """What is wrong with a translation. It may leave out words: those show in English."""
    if not isinstance(given, dict) or not given.keys() <= {"words", "counted", "plural"}:
        return ["it can have “words”, “counted” and “plural”"]
    words, found = given.get("words", {}), []
    if not isinstance(words, dict) or any(text(word, 400) for word in words.values()):
        return ["“words” has to give a text for each"]
    if unknown := sorted(words.keys() - words_of(spec)):
        found.append(f"“{unknown[0]}” isn't in the package")
    if ("counted" in given) != ("plural" in given):
        found.append("“counted” and “plural” belong together")
    elif "counted" in given:
        if (
            "counted" not in spec
            or not _counted(given["counted"])
            or not _plural(given["plural"], len(given["counted"]))
        ):
            found.append("“counted” needs as many texts with {n} as “plural” says there are")
    return found


def look(folder: Path, section: str) -> tuple[dict, dict[str, dict]]:
    """What a package says, and its translations by language. Raises Problems."""
    main = SECTIONS[section]
    allowed = rf"{re.escape(main)}|README\.md|"
    in_plugin = rf"templates(/[a-z_]+\.html)?|files(/{plugin_checking.FILE.pattern})?|"
    in_plugin += r"data(/[a-z0-9-]+\.npz)?|[a-z_]+\.py"
    more = {"features": in_plugin, "services": r"[a-z_]+\.py"}
    allowed += more.get(section, r"locale(/[a-z-]+\.json)?")
    if section != "themes":  # those are shown by their colours
        allowed += rf"|{re.escape(icons.FILE)}"
    found, allowed = [], re.compile(allowed)
    for path in sorted(folder.rglob("*")):
        name = path.relative_to(folder).as_posix()
        if "__pycache__" in path.parts:  # Python makes it where the plugin runs
            continue
        if path.is_symlink() or not allowed.fullmatch(name):
            found.append(f"{name} can't be in a package.")
    if not (folder / main).is_file():
        found.append(f"There is no {main}.")
    if found:
        raise Problems(found)
    spec = read(folder / main)
    check = problems
    if section == "themes":
        check = theme_problems
    elif section == "features":
        check = plugin_problems
    elif section == "services":
        check = service_problems
    elif isinstance(spec, dict) and "of" in spec:
        check = subtype_problems
    if found := check(spec) or (code.problems(folder, code.INTERFACES[section]) if section in code.INTERFACES else []):
        raise Problems(found)
    for name in {name for names in spec.get("scripts", {}).values() for name in names} if section == "features" else ():
        if not (folder / "files" / name).is_file():
            found.append(f"“scripts” names files/{name}, which isn't there.")
    if spec["package"] != folder.name:
        raise Problems([f"The folder is called {folder.name}, but the package {spec['package']}."])
    try:
        icons.read(folder)
    except ValueError as exc:
        found.append(f"{icons.FILE}: {exc}.")
    locale = {}
    for path in sorted((folder / "locale").glob("*.json")):
        if not LANGUAGE.fullmatch(path.stem) or path.stem == "en":
            found.append(f"locale/{path.name} isn't named after another language, such as de or pt-br.")
            continue
        locale[path.stem] = read(path)
        found += [f"locale/{path.name}: {problem}." for problem in in_language(spec, locale[path.stem])]
    if found:
        raise Problems(found)
    return spec, locale
