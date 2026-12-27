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
from pathlib import Path

# What a plugin can use of Python. Nothing here reaches a file, another machine or another program.
PYTHON = (
    "base64", "collections", "collections.abc", "csv", "dataclasses", "datetime", "decimal", "enum", "fractions",
    "functools", "hashlib", "html", "io", "itertools", "json", "math", "posixpath", "random", "re", "statistics",
    "string", "textwrap", "time", "typing", "unicodedata", "urllib.parse", "zlib",
)  # fmt: skip
# Of these only some names, since the others do reach further.
PARTS = {
    "csv": {"DictReader", "reader"}, "hashlib": {"md5", "sha1", "sha256", "sha512"}, "html": {"escape", "unescape"},
    "io": {"BytesIO", "StringIO"}, "posixpath": {"basename", "dirname", "join", "normpath", "splitext"},
    "time": {"monotonic", "sleep", "strftime", "strptime", "time"},
    "urllib.parse": {"parse_qs", "parse_qsl", "quote", "quote_plus", "unquote", "urlencode", "urljoin", "urlsplit"},
}  # fmt: skip
INTERFACES = {"features": "hoardstuff.plugins.features", "services": "hoardstuff.plugins"}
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
OF_CLASS = re.compile(r"__(init|post_init|str|repr|eq|hash|lt|le|gt|ge|len|iter|next|contains|getitem|bool|call)__")
# What a page of a plugin can't have, each with what it is called: first in its HTML, then in what fills it in.
IN_HTML = {
    r"<\s*(script|style|iframe|object|embed|link|meta|base)\b": "a tag <{0}>",
    r"\s(on[a-z]+)\s*=": "“{0}”, which runs a script",
    r"(javascript|vbscript|data)\s*:": "an address with “{0}:”",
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


class _Reader(ast.NodeVisitor):
    def __init__(self, own: set[str], interface_: str, classes: set[str]):
        self.own, self.interface, self.classes, self.modules, self.found = own, interface_, classes, {}, []

    def say(self, node, what: str) -> None:
        self.found.append(f"line {node.lineno}: {what}")

    def _name(self, node, name: str) -> None:
        if name in REFUSED:
            self.say(node, f"“{name}” isn't for plugins")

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
        if node.id in self.modules:
            self.say(node, f"“{node.id}” is only used with something behind it, as in {node.id}.name")

    def visit_Attribute(self, node):
        whose = node.value.id if isinstance(node.value, ast.Name) else ""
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
        if node.attr in OF_ARRAY:
            self.say(node, f"“{node.attr}” isn't for plugins")
        if node.attr in ("format", "format_map"):
            self.say(node, 'a text is filled in with f"…" or %, not with .format()')
        self.generic_visit(node)

    def visit_FunctionDef(self, node):
        if node.name.startswith("__") and not OF_CLASS.fullmatch(node.name):
            self.say(node, f"“{node.name}” isn't for plugins")
        self.generic_visit(node)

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
            if isinstance(node, ast.Import):
                reader.modules |= {one.asname or one.name: one.name for one in node.names}
            elif isinstance(node, ast.ImportFrom) and node.module == interface_:
                given = [one for one in node.names if one.name in ("forms", "np")]
                reader.modules |= {one.asname or one.name: one.name for one in given}
        reader.visit(tree)
    except RecursionError:
        return ["it goes too deep to be read"]
    return reader.found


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
