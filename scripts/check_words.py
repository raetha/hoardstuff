"""Finds text people see that isn't marked for translation. "Translations" in docs/development.md has the rules.

    .venv/bin/python scripts/check_words.py
    .venv/bin/python scripts/check_words.py ../hoardstuff-marketplace/features/decks

The second looks through a plugin, or a folder with several.

It can't know everything. In Python it looks for sentences, and for what is given to a label, a help text, a message
or a form's error. A line that ends in "# not shown" is left alone, and so is everything between
"# not shown from here" and "# shown again". The plugins are full of names that other services use, so only whole
sentences count there."""

import ast
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

from django.template.base import Lexer, TokenType

ROOT = Path(__file__).resolve().parent.parent / "hoardstuff"

# Names that are the same in every language, longest first.
NAMES = re.compile(
    r"\b(HoardStuff|BoardGameGeek|MusicBrainz|Open Library|Google Books|Cover Art Archive|Wikidata|UPCitemdb|TMDB|IGDB"
    r"|Trakt|Simkl|Hardcover|PriceCharting|BrickEconomy|Numista|Amazon|HTTPS|ISBN|Aa|CSV|JSON|YAML|Excel|PDF)\b|&\w+;"
)
SHOWN_ATTRIBUTES = {
    "title",
    "alt",
    "placeholder",
    "aria-label",
    "aria-description",
    "aria-roledescription",
    "label",
    "data-label",
}
MARKERS = {"_", "gettext", "gettext_lazy", "ngettext", "ngettext_lazy", "pgettext", "pgettext_lazy", "npgettext"}
MARKERS |= {"npgettext_lazy", "gettext_noop"}
SHOWN_ARGUMENTS = {"label", "help_text", "help", "placeholder", "empty_label", "verbose_name"}
SHOWN_CALLS = {"ValidationError", "add_error", "success", "error", "warning", "info", "Refused", "Unsent", "BadLook"}
# What an address of the API says to whoever writes a program.
DESCRIBING = {"door", "look_door", "loan_door", "list_door", "wish_door", "Asked"}
LOGGERS = {"log", "logger", "logging"}
# These have nothing to translate.
LEFT_ALONE = {
    "api/oauth.py",  # for whoever writes an app
    "api/describing.py",  # for whoever writes a program, in English like the guide for that
    "api/shapes.py",
    "templates/500.html",  # shown when nothing works, translations included
    "backups/restoring.py",  # for commands, which are in English like the log
    "siteconfig/copying.py",
    "env.py",
    "lookup/platforms.py",  # names
    "lookup/limits.py",
    "packages/__main__.py",  # for whoever makes a package, in English like the guide for that
    "packages/checking.py",
    "packages/code.py",
    "packages/for_plugins.py",
    "packages/plugin_checking.py",
    "packages/po.py",
    "packages/releasing.py",
    "packages/service_checking.py",
    "packages/signing.py",
    "packages/texts.py",
    "plugins/asking.py",  # the rest is for whoever makes a plugin
}
SENTENCE = re.compile(r"^[A-Z“].*[a-z]\S*\s+\S*[a-zA-Z]")


def _letters(text: str) -> bool:
    return bool(re.search(r"[^\W\d_]", NAMES.sub("", text)))


class _Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.found, self.skip = [], None

    def handle_starttag(self, tag, attributes):
        if tag in ("script", "style"):
            self.skip = tag
        given = dict(attributes)
        for name, value in given.items():
            button = name == "value" and tag == "input" and given.get("type") in ("submit", "button")
            if (name in SHOWN_ATTRIBUTES or button) and value and _letters(value):
                self.found.append((self.getpos()[0], value))

    def handle_endtag(self, tag):
        if tag == self.skip:
            self.skip = None

    def handle_data(self, data):
        if not self.skip and _letters(data):
            lead = len(data) - len(data.lstrip())
            self.found.append((self.getpos()[0] + data[:lead].count("\n"), data.strip()))


def in_template(source: str) -> list[tuple[int, str]]:
    """What is written in a page outside {% translate %} and {% blocktranslate %}."""
    kept, found, inside, line = [], [], "", 1
    for token in Lexer(source).tokenize():
        # The tokens don't hold the line breaks of comments and blocks alike, so lines are counted from the lexer's.
        gap = max(0, token.lineno - line)
        kept.append("\n" * gap)
        line += gap
        first = token.contents.split()[0] if token.contents.split() else ""
        if inside:
            if token.token_type == TokenType.BLOCK and first == inside:
                inside = ""
            elif inside.startswith("endblocktrans") and token.token_type == TokenType.BLOCK and first != "plural":
                found.append((token.lineno, f"{{% {token.contents} %}} inside a translated text"))
        elif token.token_type == TokenType.TEXT:
            kept.append(token.contents)
            line += token.contents.count("\n")
        elif token.token_type == TokenType.BLOCK and first in ("blocktranslate", "blocktrans", "comment"):
            inside = f"end{first}"
        elif token.token_type != TokenType.COMMENT and first not in ("translate", "trans", "url", "static"):
            text = re.sub(r"_\((\"[^\"]*\"|'[^']*')\)", "", token.contents)
            if "|pluralize" in text:
                found.append((token.lineno, f"{token.contents}: use {{% blocktranslate count %}}"))
            for words in re.findall(r"\"([^\"]*)\"", text):
                if SENTENCE.match(words) or (first in ("include", "with") and re.match(r"[A-Z][a-z]", words)):
                    found.append((token.lineno, words))
    page = _Page()
    page.feed("".join(kept))
    page.close()
    return sorted(found + page.found)


def _name(node) -> str:
    return getattr(node, "attr", "") or getattr(node, "id", "")


class _Code(ast.NodeVisitor):
    def __init__(self):
        self.found = []

    def visit_Expr(self, node):
        if not isinstance(node.value, ast.Constant):  # a docstring, or a note
            self.generic_visit(node)

    def _shown(self, node):
        """Something given to what people see: any words count, not only sentences."""
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and _letters(node.value):
            self.found.append((node.lineno, node.value))
        elif isinstance(node, ast.JoinedStr) and any(
            isinstance(part, ast.Constant) and _letters(part.value) for part in node.values
        ):
            self.found.append((node.lineno, ast.unparse(node)))
        else:
            self.visit(node)

    def visit_Call(self, node):
        name, owner = _name(node.func), _name(getattr(node.func, "value", None))
        if name in MARKERS:
            for given in node.args:
                if isinstance(given, ast.JoinedStr):
                    self.found.append((given.lineno, f"{ast.unparse(given)}: put values in after translating"))
            return
        if owner in LOGGERS or name in DESCRIBING or (owner, name) == ("oauth", "Wrong"):
            return
        shown = name in SHOWN_CALLS and owner in (
            "",
            "messages",
            "forms",
            "form",
            "self",
            "mail",
            "branding",
            "two_step",
        )
        for place, given in enumerate(node.args):
            field = name == "add_error" and place == 0  # the name of a field, or None
            option = name == "Option" and place in (1, 2)
            (self._shown if option or (shown and not field) else self.visit)(given)
        for given in node.keywords:
            (self._shown if given.arg in SHOWN_ARGUMENTS else self.visit)(given.value)

    def visit_JoinedStr(self, node):
        if any(isinstance(part, ast.Constant) and SENTENCE.match(part.value) for part in node.values):
            self.found.append((node.lineno, ast.unparse(node)))

    def visit_Constant(self, node):
        if isinstance(node.value, str) and SENTENCE.match(node.value):
            self.found.append((node.lineno, node.value))


def in_code(source: str) -> list[tuple[int, str]]:
    reader = _Code()
    reader.visit(ast.parse(source))
    left, off = set(), False
    for number, line in enumerate(source.splitlines(), 1):
        off = (off or line.strip() == "# not shown from here") and line.strip() != "# shown again"
        if off or line.rstrip().endswith("# not shown"):
            left.add(number)
    return [(line, text) for line, text in reader.found if line not in left]


def in_plugin(source: str) -> list[tuple[int, str]]:
    return [(line, text) for line, text in in_code(source) if re.search(r"[.!?]['\"]?$", text)]


def in_script(source: str) -> list[tuple[int, str]]:
    found = []
    for number, line in enumerate(source.splitlines(), 1):
        if line.lstrip().startswith("//"):
            continue
        rest = re.sub(r"\bn?gettext\((\"[^\"]*\"|\s|,)*", "", line)
        found += [(number, words) for words in re.findall(r"[\"`]([^\"`]*)[\"`]", rest) if SENTENCE.match(words)]
    return found


KINDS = {".html": in_template, ".txt": in_template, ".py": in_code, ".js": in_script}


def check(root: Path = ROOT) -> list[str]:
    problems = []
    for path in sorted(root.rglob("*")):
        inside = path.relative_to(root)
        if (
            path.suffix not in KINDS
            or not path.is_file()
            or root == ROOT
            and str(inside) in LEFT_ALONE
            or {"vendor", "fonts", "migrations", "management", "locale"} & set(inside.parts)
        ):
            continue
        is_service = "services" in path.relative_to(root.parent).parts or (path.parent / "service.json").exists()
        find = in_plugin if is_service else KINDS[path.suffix]
        problems += [
            f"{root.name}/{inside}:{line}: {' '.join(str(text).split())[:120]}" for line, text in find(path.read_text())
        ]
    return problems


if __name__ == "__main__":
    problems = [one for folder in sys.argv[1:] or [ROOT] for one in check(Path(folder).resolve())]
    print("\n".join(problems) or "Everything is marked.")
    sys.exit(bool(problems))
