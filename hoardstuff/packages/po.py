"""The translations of a package, as .po files: the form that Poedit, Weblate and all other tools for translators know.

A package has one for each language, `locale/de.po`, with everything that it says in it. HoardStuff reads them as they
are, so nobody has to compile anything. texts.py finds what there is to translate, and writes these files.

This needs nothing but Python, as the rest of what a package is checked with."""

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from gettext import c2py
from pathlib import Path

LANGUAGE = re.compile(r"[a-z]{2,3}(-[a-z]{2,8})?", re.ASCII)
LARGEST = 1024 * 1024  # bytes of one file
LONGEST = 4000  # letters of one text
Key = tuple[str, str]  # the context of a text, mostly none, and the text in English


@dataclass(frozen=True)
class Text:
    """Something that a package says, in English."""

    one: str
    many: str = ""  # the same about more than one thing
    context: str = ""
    in_page: bool = False  # whether it is part of the HTML of a page, as it stands
    in_code: bool = True  # and not from a description, where a % is only a %

    @property
    def key(self) -> Key:
        return self.context, self.one


@dataclass
class Entry:
    """What a .po file has about one text."""

    one: str
    many: str = ""
    context: str = ""
    said: list[str] = field(default_factory=list)  # one for each form that the language has
    unsure: bool = False  # a guess of a tool, or after the English changed. People see English until someone looks
    line: int = 0

    @property
    def key(self) -> Key:
        return self.context, self.one


@dataclass
class File:
    header: str = ""
    entries: list[Entry] = field(default_factory=list)
    gone: list[Entry] = field(default_factory=list)  # of texts that aren't in the package any more


def _is_rule(rule: str, forms: int) -> bool:
    try:
        form = c2py(rule)
        return all(0 <= form(number) < forms for number in range(1000))
    except ValueError, ArithmeticError, RecursionError:
        return False


def rule_of(header: str) -> tuple[int, str]:
    """How many forms a language has for numbers, and the rule that picks one. Raises ValueError."""
    said = re.search(r"^Plural-Forms:\s*(.*)$", header, re.MULTILINE)
    parts = re.fullmatch(
        r"nplurals\s*=\s*([1-6])\s*;\s*plural\s*=\s*([n0-9 ()?:|&=!<>%]{1,300}?)\s*;?\s*", said[1] if said else ""
    )
    if not parts or not _is_rule(parts[2], int(parts[1])):
        raise ValueError("its “Plural-Forms” has to say how the language counts, such as nplurals=2; plural=(n != 1);")
    return int(parts[1]), parts[2]


@dataclass(frozen=True)
class Catalog:
    """What a package says in one language."""

    said: dict[Key, tuple[str, ...]] = field(default_factory=dict)
    form: Callable[[int], int] = int

    def get(self, text: str, context: str = "") -> str:
        """A text in this language, or nothing when it isn't translated."""
        return self.said.get((context, text), ("",))[0]

    def count(self, one: str, number: int, context: str = "") -> str:
        """The same for one that depends on a number."""
        forms = self.said.get((context, one), ())
        return forms[self.form(number)] if len(forms) > 1 or forms and self.form(number) == 0 else ""


# ---- reading

ESCAPES = {"n": "\n", "t": "\t", "r": "\r", '"': '"', "\\": "\\"}
LINE = re.compile(r'(?:(msgctxt|msgid_plural|msgid|msgstr(?:\[(\d)\])?)\s+)?"((?:[^"\\]|\\.)*)"')


def _unescaped(text: str, line: int) -> str:
    def one(found) -> str:
        if found[1] not in ESCAPES:
            raise ValueError(f"line {line}: “{found[0]}” isn't known")
        return ESCAPES[found[1]]

    return re.sub(r"\\(.)", one, text)


def parse(content: str) -> File:
    """What is in a .po file. Raises ValueError with the line that can't be read."""
    file, now, part, unsure, gone = File(), None, "", False, False

    def done() -> None:
        nonlocal now
        if now is None:
            return
        if not now.said:
            raise ValueError(f"line {now.line}: there is no “msgstr” for “{now.one[:40]}”")
        if now.key == ("", "") and not file.header:
            file.header = now.said[0]
        else:
            (file.gone if now.line < 0 else file.entries).append(now)
        now = None

    for number, line in enumerate(content.splitlines(), 1):
        line = line.strip().removeprefix("\ufeff")
        was_gone, gone = gone, line.startswith("#~")
        if gone:
            line = line.removeprefix("#~").strip()
            if line.startswith("|"):
                continue
        elif line.startswith("#"):
            if now is not None and now.said:
                done()
            unsure = unsure or line.startswith("#,") and "fuzzy" in re.split(r"[,\s]+", line)
            continue
        if not line:
            continue
        if not (found := LINE.fullmatch(line)):
            raise ValueError(f"line {number}: it can't be read")
        word, form, text = found[1], found[2], _unescaped(found[3], number)
        if word and (word == "msgctxt" or word == "msgid" and part != "msgctxt" or gone != was_gone):
            done()
        if word in ("msgctxt", "msgid") and now is None:
            now, unsure = Entry("", unsure=unsure, line=-number if gone else number), False
        if now is None or not word and not part:
            raise ValueError(f"line {number}: it belongs to nothing")
        part = word or part
        match part:
            case "msgctxt":
                now.context += text
            case "msgid":
                now.one += text
            case "msgid_plural":
                now.many += text
            case _:
                if word:
                    if int(form or 0) != len(now.said):
                        raise ValueError(f"line {number}: the forms have to be in order, from 0")
                    now.said.append("")
                now.said[-1] += text
    done()
    return file


def read(path: Path) -> File:
    """Raises ValueError for what isn't a .po file."""
    if path.stat().st_size > LARGEST:
        raise ValueError(f"it is larger than {LARGEST // 1024} KB")
    try:
        return parse(path.read_text(encoding="utf-8"))
    except UnicodeDecodeError as exc:
        raise ValueError("it isn't a text in UTF-8") from exc


# ---- checking

# "90% silver" has nothing to fill in, so a space never counts.
FILLED_IN = re.compile(r"%(?:%|\((\w+)\)[#0+-]*[\d.]*[sdifr]|([#0+-]*[\d.]*[sdifr]))|\{(\w*)\}")
IN_DESCRIPTION = re.compile(r"\{(\w*)\}()()")
TAG = re.compile(r"<[^<>]*>")


def _filled_in(text: str, in_code: bool) -> tuple[set[str], list[str]]:
    """What a text has for values to come: those with a name, and those that go by their order."""
    found = [one for one in (FILLED_IN if in_code else IN_DESCRIPTION).finditer(text) if one[0] != "%%"]
    return {one[0] for one in found if not one[2]}, [one[0] for one in found if one[2]]


def wrong_with(text: Text, said: str, *, counts: bool = False) -> str:
    """What is wrong with one translation, or nothing. A mistake here would break a page, or put in a tag that nobody
    looked at. With *counts* it is one form of several, which needn't repeat the number: "one book"."""
    of = [_filled_in(one, text.in_code) for one in (text.one, text.many) if one]
    names, in_order = set().union(*(one[0] for one in of)), of[-1][1]
    given, ordered = _filled_in(said, text.in_code)
    if len(said) > LONGEST or "\x00" in said:
        return "is too long, or has a sign that can't be shown"
    if unknown := sorted(given - names):
        return f"has {unknown[0]}, which the English doesn't"
    if not counts and (lost := sorted(names - given)):
        return f"lost {lost[0]}"
    if ordered != in_order and not (counts and not ordered):
        return f"has to have {' '.join(in_order) or 'no % with a letter behind it'}, as the English does"
    alone = ["%" in re.sub(FILLED_IN, "", one) for one in (said, text.one)]
    if text.in_code and (names or in_order or text.in_page) and alone == [True, False]:
        return "has a % by itself: write %%"
    if text.in_page:
        tags = [sorted(TAG.findall(one)) for one in (text.one, text.many) if one]
        if sorted(TAG.findall(said)) not in tags or said.count("<") not in (text.one.count("<"), text.many.count("<")):
            return "has to have the same tags, such as <strong>, as the English does"
        if said.count('"') > max(text.one.count('"'), text.many.count('"')):
            return "can't have a plain \": use the marks of your language, such as „ and “"
    return ""


def catalog(file: File, texts: dict[Key, Text]) -> tuple[Catalog, list[str]]:
    """What can be used of a file, and what is wrong with it. *texts* is what the package says."""
    found, said, forms, rule = [], {}, 0, "0"
    if any(entry.many for entry in file.entries):
        try:
            forms, rule = rule_of(file.header)
        except ValueError as exc:
            return Catalog(), [str(exc)]
    for entry in file.entries:
        what = f"line {entry.line}: “{entry.one[:60]}”"
        text = texts.get(entry.key)
        if not text or bool(text.many) != bool(entry.many) or text.many and text.many != entry.many:
            found.append(f"{what} isn't in the package. Bring the file up to date: see the guide, “Translations”")
        elif entry.key in said:
            found.append(f"{what} is in there twice")
        elif len(entry.said) != (forms if entry.many else 1):
            found.append(f"{what} needs {forms if entry.many else 1} “msgstr”")
        elif entry.unsure or not all(entry.said):
            continue  # it shows in English
        elif wrong := next(filter(None, (wrong_with(text, one, counts=bool(text.many)) for one in entry.said)), ""):
            found.append(f"{what} {wrong}")
        else:
            said[entry.key] = tuple(entry.said)
    return Catalog(said, c2py(rule)), found


# ---- writing


def _quoted(text: str) -> str:
    escaped = text.replace("\\", "\\\\").replace('"', '\\"').replace("\t", "\\t").replace("\r", "\\r")
    lines = escaped.replace("\n", "\\n\n").split("\n")
    lines = lines if lines[-1] else lines[:-1] or [""]
    return f'"{lines[0]}"' if len(lines) == 1 else "\n".join(['""', *(f'"{line}"' for line in lines)])


def written(entry: Entry, notes: list[str] = (), flags: list[str] = (), gone: bool = False) -> str:
    """One text, as it stands in a file. *notes* are for whoever translates."""
    flags = [*(["fuzzy"] if entry.unsure else []), *flags]
    rows = [f"#. {note}" for note in notes] + ([f"#, {', '.join(flags)}"] if flags else [])
    if entry.context:
        rows.append(f"msgctxt {_quoted(entry.context)}")
    rows.append(f"msgid {_quoted(entry.one)}")
    if entry.many:
        rows.append(f"msgid_plural {_quoted(entry.many)}")
        rows += [f"msgstr[{number}] {_quoted(one)}" for number, one in enumerate(entry.said)]
    else:
        rows.append(f"msgstr {_quoted(entry.said[0])}")
    lines = "\n".join(rows).split("\n")
    return "\n".join(f"#~ {line}" if gone and not line.startswith("#") else line for line in lines) + "\n"
