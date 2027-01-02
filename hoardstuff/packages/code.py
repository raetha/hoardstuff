"""Whether the code and the pages of a plugin keep to the interface that it has: hoardstuff/plugins/features.py, or
hoardstuff/plugins/__init__.py for a service.

This finds what goes around it: another library, the database, a file, a name that is HoardStuff's own business. It
isn't a wall. Python has none, and someone determined gets past any check like this. It stops mistakes, and makes
whatever is odd stand out for whoever reads the code before it is signed.

This needs nothing but Python, as the rest of what a package is checked with."""

import ast
import importlib
import re
from functools import cache
from html import unescape
from pathlib import Path

# What a plugin can use of Python. Nothing here reaches a file, another machine or another program.
PYTHON = (
    "base64", "collections", "collections.abc", "csv", "dataclasses", "datetime", "decimal", "enum", "fractions",
    "functools", "hashlib", "html", "io", "itertools", "json", "math", "posixpath", "random", "re", "statistics",
    "string", "textwrap", "time", "typing", "unicodedata", "urllib.parse", "zlib",
)  # fmt: skip
# Of these only some names, since the others do reach further.
PARTS = {
    "csv": {"DictReader", "reader"},
    "dataclasses": {"KW_ONLY", "asdict", "astuple", "dataclass", "field", "fields", "replace"},
    "enum": {"Enum", "Flag", "IntEnum", "IntFlag", "StrEnum", "auto", "unique"},
    "functools": {"cache", "cached_property", "cmp_to_key", "lru_cache", "partial", "reduce", "total_ordering"},
    "hashlib": {"md5", "sha1", "sha256", "sha512"}, "html": {"escape", "unescape"},
    "io": {"BytesIO", "StringIO"}, "posixpath": {"basename", "dirname", "join", "normpath", "splitext"},
    "string": {"ascii_letters", "ascii_lowercase", "ascii_uppercase", "capwords", "digits", "hexdigits", "punctuation"},
    "time": {"monotonic", "sleep", "strftime", "strptime", "time"},
    "typing": {
        "Any", "ClassVar", "Final", "Literal", "NamedTuple", "Optional", "Protocol", "Self", "TypedDict", "Union",
        "cast",
    },
    "urllib.parse": {"parse_qs", "parse_qsl", "quote", "quote_plus", "unquote", "urlencode", "urljoin", "urlsplit"},
}  # fmt: skip
INTERFACES = {"features": "hoardstuff.plugins.features", "services": "hoardstuff.plugins"}
# Of these, what is inside is Python's own, and leads to all the rest. A name of one is never passed on, either.
MODULES = {*PYTHON, *(name.partition(".")[0] for name in PYTHON), "forms", "np"}
# Ways to run a text as code, or to reach what has another name than it seems.
REFUSED = {
    "__builtins__", "__import__", "__loader__", "__spec__", "breakpoint", "compile", "delattr", "dir", "eval", "exec",
    "exit", "getattr", "globals", "help", "input", "locals", "memoryview", "open", "quit", "setattr", "vars",
    "get_type_hints", "make_dataclass", "ForwardRef",
}  # fmt: skip
# What of Django's forms is offered: the rest of that module leads anywhere.
FORMS = {
    "BooleanField", "CharField", "CheckboxInput", "CheckboxSelectMultiple", "ChoiceField", "DateField", "DateInput",
    "DecimalField", "Form", "HiddenInput", "IntegerField", "MultipleChoiceField", "NumberInput", "RadioSelect",
    "Select", "TextInput", "Textarea", "ValidationError",
}  # fmt: skip
# And of numpy: what calculates, and nothing that reads or writes a file. What an array itself can do of that is refused
# by name.
NUMPY = {
    "abs", "arange", "argmax", "argmin", "argsort", "array", "asarray", "bool_", "broadcast_to", "ceil", "clip",
    "concatenate", "cos", "cumsum", "diff", "dot", "dtype", "einsum", "exp", "eye", "float16", "float32", "float64",
    "floor", "frombuffer", "full", "int16", "int32", "int64", "int8", "isfinite", "log", "maximum", "mean", "median",
    "minimum", "ones", "outer", "pi", "rint", "sin", "sort", "sqrt", "square", "stack", "std", "sum", "tanh", "triu",
    "triu_indices", "uint16", "uint32", "uint64", "uint8", "unique", "where", "zeros",
}  # fmt: skip
OF_LINALG = {"det", "eigh", "eigvalsh", "inv", "norm", "solve", "svd"}  # with np.linalg before it, and never without
OF_ARRAY = {"ctypes", "data_as", "dump", "dumps", "tofile"}
# From what runs, these lead to everything that Python has loaded, and from a form to any file.
OF_RUNNING = re.compile(
    r"(gi|cr|ag|tb)_(frame|code|next|await|yieldfrom|origin)|f_(back|builtins|code|globals|locals)|renderer"
)
DJANGO = {"_meta", "_default_manager", "_base_manager"}
OF_CLASS = re.compile(r"__(init|post_init|str|repr|eq|hash|lt|le|gt|ge|len|iter|next|contains|getitem|bool|call)__")
OWN_NAMES = re.compile(r"__(all|name|slots)__")  # with two underscores, what a file can have beside functions
# What a page of a plugin can't have, each with what it is called: first in its HTML, then in what fills it in.
ELSEWHERE = "“{0}” with an address elsewhere, which a browser would load by itself"
IN_HTML = {
    r"<\s*(script|style|iframe|object|embed|link|meta|base)\b": "a tag <{0}>",
    r"\s(on[a-z]+)\s*=": "“{0}”, which runs a script",
    r"(javascript|vbscript|data)\s*:": "an address with “{0}:”",
    r"""\s(src|srcset|poster|background|action|formaction|ping)\s*=\s*["']?\s*(?:https?:)?//""": ELSEWHERE,
}
IN_TAGS = {
    r"\|\s*(safe|safeseq)\b": "“{0}”, which shows a text as if it were part of the page",
    r"\{%\s*(autoescape|load|debug|extends)\b": "“{0}”",
}


@cache
def names_of(module: str) -> frozenset[str]:
    """What a module offers."""
    if own := {"forms": FORMS, "np": NUMPY, **PARTS}.get(module):
        return frozenset(own)
    found = importlib.import_module(module)
    return frozenset(getattr(found, "__all__", None) or [name for name in dir(found) if name[0] != "_"])


@cache
def interface(name: str = INTERFACES["features"]) -> frozenset[str]:
    """What the interface offers, read from its file so that checking a package doesn't need Django."""
    path = Path(__file__).parent.parent / "plugins" / ("features.py" if name.endswith("features") else "__init__.py")
    for one in ast.parse(path.read_text()).body:
        if isinstance(one, ast.Assign) and one.targets[0].id == "__all__":
            return frozenset(ast.literal_eval(one.value))
    raise LookupError("the interface doesn't say what is in it")


@cache
def not_theirs(interface_: str) -> frozenset[str]:
    """The names with an underscore that HoardStuff's own stand-ins have, which are never for a plugin. In a class of
    its own, a plugin can have such names. But what is written there as self can be anything that someone hands over,
    so these are refused wherever they are."""
    found = {*DJANGO}
    given = ("here", "around", "working", "running", "features") if interface_.endswith("features") else ("base",)
    for name in given:
        for node in ast.walk(ast.parse((Path(__file__).parent.parent / "plugins" / f"{name}.py").read_text())):
            if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "self":
                found.add(node.attr)
            elif isinstance(node, ast.ClassDef):
                found |= {one.name for one in node.body if isinstance(one, ast.FunctionDef)}
                given = [one for one in node.body if isinstance(one, ast.Assign | ast.AnnAssign)]
                found |= {one.id for some in given for one in ast.walk(some) if isinstance(one, ast.Name)}
    return frozenset(name for name in found if name.startswith("_") and name.strip("_") and name[:2] != "__")


def _own_modules(node, own: set[str]) -> dict[str, str]:
    """The files of the plugin that an import brings, by what it calls them."""
    if isinstance(node, ast.ImportFrom) and node.level and not node.module:
        return {one.asname or one.name: one.name for one in node.names if one.name in own}
    return {}


class _Reader(ast.NodeVisitor):
    def __init__(self, own: set[str], interface_: str, classes: set[str]):
        self.own, self.interface, self.classes, self.modules, self.found = own, interface_, classes, {}, []
        self.files = {}  # of the plugin itself, that it imports as a whole
        self.all_files = set()  # the same, also where a function has something else by that name

    def say(self, node, what: str) -> None:
        self.found.append(f"line {node.lineno}: {what}")

    def _name(self, node, name: str) -> None:
        if name in REFUSED:
            self.say(node, f"“{name}” isn't for plugins")
        elif name.startswith("__") and name.endswith("__") and not OWN_NAMES.fullmatch(name):
            self.say(node, f"“{name}” isn't for plugins")

    def _taken(self, node, name: str) -> None:
        if name in not_theirs(self.interface):
            self.say(node, f"“{name}” is a name of HoardStuff's own: call it something else")

    def visit_Import(self, node):
        for one in node.names:
            if one.name not in PYTHON or "." in one.name:
                self.say(node, f"“{one.name}” isn't for plugins")
            self.modules[one.asname or one.name] = one.name

    def visit_ImportFrom(self, node):
        source, names = node.module or "", [one.name for one in node.names]
        if node.level:
            inside = {source} if source else {*names}
            if node.level > 1 or not inside <= self.own:
                self.say(node, "it imports a file that isn't in the plugin")
            offered = None
            if source and (passed := MODULES & {*names}):
                self.say(node, f"“{min(passed)}” is imported from where it is, not from another file of the plugin")
        elif source == self.interface:
            offered = interface(source)
        elif source in PYTHON:
            offered = names_of(source)
        else:
            return self.say(node, f"“{source}” isn't for plugins")
        for name in names:
            if name == "*" or offered is not None and name not in offered:
                self.say(node, f"“{name}” of {source or 'the plugin'} isn't for plugins")
            self._name(node, name)

    def visit_Name(self, node):
        self._name(node, node.id)
        if node.id in self.modules or node.id in self.files:
            self.say(node, f"“{node.id}” is only used with something behind it, as in {node.id}.name")

    def visit_Attribute(self, node):
        whose = node.value.id if isinstance(node.value, ast.Name) else ""
        if whose in self.files:
            # What that file imported is in it too, and would lead on to all that Python has loaded.
            if node.attr in MODULES or node.attr in self.own or node.attr.startswith("_"):
                self.say(node, f"“{whose}.{node.attr}” isn't for plugins")
            return
        if node.attr in OF_LINALG and isinstance(node.value, ast.Attribute) and node.value.attr == "linalg":
            if isinstance(node.value.value, ast.Name) and self.modules.get(node.value.value.id) == "np":
                return
        if whose in self.modules:
            if self.modules[whose] in (*PYTHON, "forms", "np") and node.attr not in names_of(self.modules[whose]):
                self.say(node, f"“{whose}.{node.attr}” isn't for plugins")
            return
        of_parent = isinstance(node.value, ast.Call) and isinstance(node.value.func, ast.Name)
        of_parent = of_parent and node.value.func.id == "super" and OF_CLASS.fullmatch(node.attr)
        own = whose in ("self", "cls", *self.classes) and not node.attr.startswith("__")
        if node.attr.startswith("_") and not own and not of_parent:
            self.say(node, f"“{node.attr}” is the business of who made it")
        self._taken(node, node.attr)
        if node.attr in OF_ARRAY or OF_RUNNING.fullmatch(node.attr):
            self.say(node, f"“{node.attr}” isn't for plugins")
        if node.attr in ("format", "format_map"):
            self.say(node, 'a text is filled in with f"…" or %, not with .format()')
        self.generic_visit(node)

    def visit_Global(self, node):
        for name in {*node.names} & (self.all_files | self.modules.keys()):
            self.say(node, f"“{name}” is only used with something behind it, as in {name}.name")

    visit_Nonlocal = visit_Global

    def visit_Call(self, node):
        if isinstance(node.func, ast.Name) and node.func.id == "type" and (len(node.args) != 1 or node.keywords):
            self.say(node, "“type” only says what something is, and makes nothing")
        self.generic_visit(node)

    def visit_ClassDef(self, node):
        if node.keywords:
            self.say(node, f"“{node.keywords[0].arg}” isn't for plugins")
        if any(isinstance(base, ast.Name) and base.id == "type" for base in node.bases):
            self.say(node, "“type” isn't for plugins")
        for one in node.body:  # a dataclass makes a way to read such a name of anything
            if isinstance(one, ast.FunctionDef):
                self._taken(one, one.name)
            for name in ast.walk(one) if isinstance(one, ast.Assign | ast.AnnAssign) else ():
                if isinstance(name, ast.Name) and isinstance(name.ctx, ast.Store):
                    self._taken(name, name.id)
        self.generic_visit(node)

    def visit_MatchClass(self, node):
        """case Thing(_item=x) reads a name too."""
        for name in node.kwd_attrs:
            if name.startswith("_"):
                self.say(node, f"“{name}” is the business of who made it")
        self.generic_visit(node)

    def visit_FunctionDef(self, node):
        if node.name.startswith("__") and not OF_CLASS.fullmatch(node.name):
            self.say(node, f"“{node.name}” isn't for plugins")
        for part in (node.args, *node.decorator_list, *filter(None, [node.returns])):
            self.visit(part)
        # What a function is given can have the name of a file of the plugin.
        before, given = self.files, {one.arg for one in ast.walk(node.args) if isinstance(one, ast.arg)}
        self.files = {name: file for name, file in before.items() if name not in given}
        for part in node.body:
            self.visit(part)
        self.files = before

    visit_AsyncFunctionDef = visit_FunctionDef


def in_code(text: str, own: set[str], interface_: str = INTERFACES["features"]) -> list[str]:
    """What isn't right in a file of Python. *own* are the names of the plugin's files."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError, MemoryError) as exc:
        return [f"line {getattr(exc, 'lineno', None) or 1}: it isn't Python that can be read"]
    reader = _Reader(own, interface_, {node.name for node in tree.body if isinstance(node, ast.ClassDef)})
    try:
        # What is imported comes first, wherever it stands.
        for node in ast.walk(tree):
            reader.files |= _own_modules(node, own)
            if isinstance(node, ast.Import):
                reader.modules |= {one.asname or one.name: one.name for one in node.names}
            elif isinstance(node, ast.ImportFrom) and node.module == interface_:
                given = [one for one in node.names if one.name in ("forms", "np")]
                reader.modules |= {one.asname or one.name: one.name for one in given}
        reader.all_files = {*reader.files}
        reader.visit(tree)
    except RecursionError:
        return ["it goes too deep to be read"]
    return reader.found


# What a browser loads or sends by itself, which would tell another website what someone looks at, and could take along
# what the page has on it. An address that people open themselves is fine.
LOADS = {"action", "background", "data", "formaction", "ping", "poster", "src", "srcset", "xlink:href"}
TAG = re.compile(r"""<[a-z](?:"[^"]*"|'[^']*'|[^'">])*+(>?)""", re.IGNORECASE)
VALUE = re.compile(r"""(?<![^\s"'/])([^\s=>"'/]++)\s*=\s*("[^"]*"|'[^']*'|[^\s>]*)""")
NEVER = re.compile(r"<(script|style|iframe|object|embed|link|meta|base|image|feimage)\b", re.IGNORECASE)


def _leads_out(name: str, value: str) -> bool:
    """Whether an attribute can make a browser load something from elsewhere, or run a script."""
    if name.startswith("on"):
        return True
    if name not in LOADS and name != "style":
        return False
    value = re.sub(r"[\x00-\x20]", "", unescape(value.strip("\"'")))
    if name == "style":
        return bool(re.search(r"url|image|\\", value, re.IGNORECASE))
    return bool(re.search(r"[/\\]{2}|^[a-z][a-z0-9+.-]*:", value, re.IGNORECASE))


def in_shown(html: str) -> list[str]:
    """What isn't right in a page of a plugin once it is filled in: what its template can't have may come from its
    code."""
    found = []
    for tag in TAG.finditer(html):
        if not tag[1]:
            found.append("a tag that doesn't end")
        if never := NEVER.match(tag[0]):
            found.append(f"a tag <{never[1]}>")
        found += [f"“{one[1]}” that leads out" for one in VALUE.finditer(tag[0]) if _leads_out(one[1].lower(), one[2])]
    return found


def in_page(text: str) -> list[str]:
    """What isn't right in a template."""
    html = re.sub(r"\{%.*?%\}", lambda tag: "\n" * tag[0].count("\n"), text, flags=re.DOTALL)
    return [
        f"line {text.count(chr(10), 0, found.start()) + 1}: it has {what.format(found[1])}"
        for text, forbidden in ((html, IN_HTML), (text, IN_TAGS))
        for pattern, what in forbidden.items()
        for found in re.finditer(pattern, text, re.IGNORECASE)
    ]


def problems(folder: Path, interface_: str = INTERFACES["features"]) -> list[str]:
    """What isn't right in the files of a plugin."""
    code, pages = sorted(folder.glob("*.py")), sorted(folder.glob("templates/*.html"))
    own, found = {path.stem for path in code}, []
    for path in (*code, *pages):
        name = path.relative_to(folder).as_posix()
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            found.append(f"{name} isn't a text in UTF-8.")
            continue
        found += [
            f"{name}, {one}." for one in (in_code(text, own, interface_) if path.suffix == ".py" else in_page(text))
        ]
    return found
