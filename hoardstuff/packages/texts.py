"""Everything that a package says to people, for translating it: from its description, and from the code, the pages and
the scripts of a plugin.

    python -m hoardstuff.packages --language de path/to/features/decks

writes `locale/de.po` in that package, or brings the one that is there up to date. What is translated already stays.
A text that changed a little keeps its translation too, marked as unsure until someone looks at it.

This needs nothing but Python, as the rest of what a package is checked with."""

import ast
import json
import re
from dataclasses import replace
from difflib import get_close_matches
from pathlib import Path

from . import for_plugins, po
from .po import Entry, Text

# What marks a text in code, and which of what it is given are texts: the English, the same for more, the context.
MARKS = {
    "gettext": (0, None, None), "gettext_lazy": (0, None, None), "gettext_noop": (0, None, None),
    "ngettext": (0, 1, None), "pgettext": (1, None, 0), "pgettext_lazy": (1, None, 0),
}  # fmt: skip


# ---- descriptions

# What there can be at the top of a description: the longest text. checking.py compares.
WORDS = {"name": 60, "about": 200, "one": 60, "noun": 30, "maker": 30, "additions": 40}


def words_of(spec: dict) -> set[str]:
    """Everything in a description that a translation can say in another language."""
    found = {spec[name] for name in WORDS if name in spec}
    found |= {value for name, value in spec.get("features", {}).items() if name == "by_maker"}
    found |= set(spec.get("asks", {}).values()) | for_plugins.words_of(spec.get("plugins", {}))
    found |= {file["name"] for file in spec.get("fetches", {}).values()}
    for choice in spec.get("choices", {}).values():
        found |= {*choice["options"], *choice["options"].values(), choice.get("hint", "")}
    for part in ("facts", "charts"):
        for entry in spec.get("statistics", {}).get(part, ()):
            found |= {entry[name] for name in ("label", "largest", "says", "paid", "years") if name in entry}
    for field in spec.get("fields", ()):
        found |= {field[name] for name in ("label", "hint", "unit", "column") if isinstance(field.get(name), str)}
        found |= set(field.get("options", ()))
    return found - {""}


def _described(spec: dict, where: str) -> list[tuple[str, Text]]:
    found = [(where, Text(word, in_code=False)) for word in words_of(spec)]
    if "counted" in spec:
        found.append((where, Text(*spec["counted"], in_code=False)))
    order = json.dumps(spec, ensure_ascii=False)
    return sorted(found, key=lambda one: (order.find(json.dumps(one[1].one, ensure_ascii=False)), one[1].one))


# ---- code


def _names(tree: ast.Module) -> dict[str, str]:
    """What the marks are called in a file: `from … import gettext_noop as _` makes one of _."""
    found = {"_": "gettext"} | {name: name for name in MARKS}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            found |= {one.asname: one.name for one in node.names if one.asname and one.name in MARKS}
    return found


def in_code(source: str, where: str) -> list[tuple[str, Text]]:
    tree, found = ast.parse(source), []
    names = _names(tree)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name) or node.func.id not in names:
            continue
        places = MARKS[names[node.func.id]]
        given = ["" if place is None else _written(node.args, place) for place in places]
        if None in given:
            continue  # a word from somewhere else, such as one of its own lists, which is marked there
        one, many, context = given
        found.append((node.lineno, f"{where}:{node.lineno}", Text(one, many, context)))
    return [(at, text) for _line, at, text in sorted(found, key=lambda one: one[0])]


def _written(given: list, place: int) -> str | None:
    node = given[place] if place < len(given) else None
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


# ---- pages

IN_QUOTES = r"(?:\"((?:[^\"\\]|\\.)*)\"|'((?:[^'\\]|\\.)*)')"
PIECE = re.compile(r"(\{%.*?%\}|\{\{.*?\}\}|\{#.*?#\})")  # as Django's own: none goes over a line break
TRANSLATE = re.compile(rf"(?:translate|trans)\s+{IN_QUOTES}(.*)", re.DOTALL)
CONTEXT = re.compile(rf"\bcontext\s+{IN_QUOTES}")
MARKED = re.compile(rf"(?<!\w)_\({IN_QUOTES}\)")


def _quoted(found, first: int = 1) -> str:
    return re.sub(r"\\(.)", r"\1", found[first] or found[first + 1] or "") if found else ""


def in_page(source: str, where: str) -> list[tuple[str, Text]]:
    """Those of a template, written as Django looks for them: a % is doubled, and {{ name }} is %(name)s."""
    found, line, block = [], 1, None
    for piece in PIECE.split(source):
        at, inside = f"{where}:{line}", piece[2:-2].strip() if piece[:2] in ("{%", "{{") else ""
        line += piece.count("\n")
        if block is not None:  # [where, the tag, the text for one, and for more]
            if piece.startswith("{%") and inside.split()[:1] in (["endblocktranslate"], ["endblocktrans"]):
                trim = "trimmed" in block[1].split()
                texts = [re.sub(r"\s*\n\s*", " ", text.strip()) if trim else text for text in block[2:]]
                found.append((block[0], Text(*texts[:1], *texts[1:2] or [""], _quoted(CONTEXT.search(block[1])), True)))
                block = None
            elif piece.startswith("{%") and inside == "plural":
                block.append("")
            else:
                block[-1] += f"%({inside})s" if piece.startswith("{{") else piece.replace("%", "%%")
            continue
        if not inside:
            continue
        if piece.startswith("{%") and inside.split()[0] in ("blocktranslate", "blocktrans"):
            block = [at, inside, ""]
        elif piece.startswith("{%") and (marked := TRANSLATE.fullmatch(inside)):
            text, context = _quoted(marked).replace("%", "%%"), _quoted(CONTEXT.search(marked[3]))
            found.append((at, Text(text, context=context, in_page=True)))
        found += [(at, Text(_quoted(one).replace("%", "%%"), in_page=True)) for one in MARKED.finditer(inside)]
    return found


# ---- scripts

IN_SCRIPT = re.compile(rf"\b(n|p)?gettext\(\s*{IN_QUOTES}(?:\s*,\s*{IN_QUOTES})?")


def in_script(source: str, where: str) -> list[tuple[str, Text]]:
    found = []
    for one in IN_SCRIPT.finditer(source):
        first, second = _quoted(one, 2), _quoted(one, 4)
        text = {"n": Text(first, second), "p": Text(second, context=first)}.get(one[1], Text(first))
        found.append((f"{where}:{source.count(chr(10), 0, one.start()) + 1}", text))
    return found


# ---- a whole package


def of(folder: Path, spec: dict, main: str) -> dict[po.Key, tuple[Text, list[str]]]:
    """Each text of a package, with where it is. *main* is the name of its description."""
    every = _described(spec, main)
    for pattern, read in (("*.py", in_code), ("templates/*.html", in_page), ("files/*.js", in_script)):
        for path in sorted(folder.glob(pattern)):
            every += read(path.read_text(encoding="utf-8"), path.relative_to(folder).as_posix())
    found = {}
    for where, text in every:
        if not text.one.strip():
            continue
        known, places = found.get(text.key, (text, []))
        found[text.key] = (
            replace(
                known, many=known.many or text.many, in_page=known.in_page or text.in_page,
                in_code=known.in_code or text.in_code,
            ),
            [*places, where],
        )  # fmt: skip
    return found


# ---- the files of translators

ONE_FORM = "nplurals=1; plural=0;"
ABOVE_ONE = "nplurals=2; plural=(n > 1);"
SLAVIC = (
    "nplurals=3; plural=(n%10==1 && n%100!=11 ? 0 : n%10>=2 && n%10<=4 && (n%100<10 || n%100>=20) ? 1 : 2);"
)  # fmt: skip
CZECH = "nplurals=3; plural=(n==1 ? 0 : n>=2 && n<=4 ? 1 : 2);"
COUNTING = {  # how languages count that don't do it as English does
    **dict.fromkeys(("id", "ja", "ko", "ms", "my", "th", "vi", "zh"), ONE_FORM),
    **dict.fromkeys(("fa", "fr", "pt-br", "tr"), ABOVE_ONE),
    **dict.fromkeys(("be", "bs", "hr", "ru", "sr", "uk"), SLAVIC),
    **dict.fromkeys(("cs", "sk"), CZECH),
    "ar": ("nplurals=6; plural=(n==0 ? 0 : n==1 ? 1 : n==2 ? 2 : n%100>=3 && n%100<=10 ? 3 : n%100>=11 ? 4 : 5);"),
    "ga": "nplurals=5; plural=(n==1 ? 0 : n==2 ? 1 : n<7 ? 2 : n<11 ? 3 : 4);",
    "lt": "nplurals=3; plural=(n%10==1 && n%100!=11 ? 0 : n%10>=2 && (n%100<10 || n%100>=20) ? 1 : 2);",
    "lv": "nplurals=3; plural=(n%10==1 && n%100!=11 ? 0 : n!=0 ? 1 : 2);",
    "pl": "nplurals=3; plural=(n==1 ? 0 : n%10>=2 && n%10<=4 && (n%100<10 || n%100>=20) ? 1 : 2);",
    "ro": "nplurals=3; plural=(n==1 ? 0 : n==0 || (n%100>0 && n%100<20) ? 1 : 2);",
    "sl": "nplurals=4; plural=(n%100==1 ? 0 : n%100==2 ? 1 : n%100==3 || n%100==4 ? 2 : 3);",
}


def _header(language: str) -> str:
    rule = COUNTING.get(language) or COUNTING.get(language.partition("-")[0], "nplurals=2; plural=(n != 1);")
    lines = (
        f"Language: {language}", "MIME-Version: 1.0", "Content-Type: text/plain; charset=UTF-8",
        "Content-Transfer-Encoding: 8bit", f"Plural-Forms: {rule}",
    )  # fmt: skip
    return "".join(f"{line}\n" for line in lines)


def _taken_over(text: Text, before: dict, lost: dict, forms: int) -> Entry:
    """What is known of a text already, or of one much like it that isn't there any more."""
    entry = before.get(text.key)
    unsure = entry.unsure if entry else False
    if entry and entry.many != text.many:
        entry, unsure = (entry if bool(entry.many) == bool(text.many) else None), True
    if not entry:
        alike = [one for one in lost.values() if one.context == text.context and bool(one.many) == bool(text.many)]
        close = get_close_matches(text.one, [one.one for one in alike], 1, 0.75)
        entry, unsure = next((one for one in alike if close and one.one == close[0]), None), True
    said = entry.said if entry and len(entry.said) == (forms if text.many else 1) else []
    said = said or [""] * (forms if text.many else 1)
    return Entry(text.one, text.many, text.context, said, unsure and any(said))


def brought_up_to_date(texts: dict[po.Key, tuple[Text, list[str]]], file: po.File, language: str) -> str:
    """The content of a .po file with every text, and what *file* had for it."""
    header = file.header or _header(language)
    forms, _rule = po.rule_of(header)
    before = {entry.key: entry for entry in (*file.gone, *file.entries) if any(entry.said)}
    lost = {key: entry for key, entry in before.items() if key not in texts}
    parts = [po.written(Entry("", said=[header]))]
    for text, places in texts.values():
        notes = [f"In {', '.join(places[:4])}" + (" and others" if len(places) > 4 else "")]
        flags = ["python-format"] if text.in_code and re.search(r"%(\(\w+\))?[sd]", text.one + text.many) else []
        parts.append(po.written(_taken_over(text, before, lost, forms), notes, flags))
    parts += [po.written(entry, gone=True) for entry in lost.values()]
    return "\n".join(parts)


def write(folder: Path, spec: dict, main: str, language: str) -> tuple[int, int]:
    """Makes or renews the file of a language. Says how many texts there are, and how many of them are translated.
    Raises ValueError when the one that is there can't be read."""
    path = folder / "locale" / f"{language}.po"
    texts = of(folder, spec, main)
    content = brought_up_to_date(texts, po.read(path) if path.exists() else po.File(), language)
    path.parent.mkdir(exist_ok=True)
    path.write_text(content, encoding="utf-8")
    done = sum(all(entry.said) and not entry.unsure for entry in po.parse(content).entries)
    return len(texts), done
