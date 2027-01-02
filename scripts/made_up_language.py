"""Makes a made-up language, to see whether everything on screen can be translated.

    .venv/bin/python scripts/made_up_language.py             # makes it
    .venv/bin/python scripts/made_up_language.py --remove    # takes it away again

Pick "Xx" as the language of a server that is started after that. What HoardStuff itself says then stands between ⟦
and ⟧, and what a package says between ⟪ and ⟫. Whatever has neither can't be translated, apart from names and what
people typed. Nothing that this writes is ever committed."""

import shutil
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from hoardstuff.packages import checking, po, texts  # noqa: E402

LANGUAGE = "xx"
OURS = ROOT / "hoardstuff"
LOCALE = OURS / "locale" / LANGUAGE
INCLUDED = OURS / "packages" / "included"
RULE = "nplurals=2; plural=(n != 1);"
DAYS = {"j F Y", "j M Y", "j F", "F Y", "j M"}  # forms of a day, whose letters mean something


def _marked(text: str, marks: str) -> str:
    return text if text in DAYS else f"{marks[0]}{text}{marks[1]}"


def _compiled(found: dict[str, str]) -> bytes:
    """A .mo file. https://www.gnu.org/software/gettext/manual/html_node/MO-Files.html"""
    rows = sorted((key.encode(), said.encode()) for key, said in found.items())
    start, where, body = 28 + 16 * len(rows), [], b""
    for side in (0, 1):
        for row in rows:
            where.append(struct.pack("<II", len(row[side]), start + len(body)))
            body += row[side] + b"\0"
    head = struct.pack("<7I", 0x950412DE, 0, len(rows), 28, 28 + 8 * len(rows), 0, 0)
    return head + b"".join(where) + body


def _ours() -> None:
    for domain, kinds in (
        ("django", {"*.html": texts.in_page, "*.txt": texts.in_page, "*.py": texts.in_code}),
        ("djangojs", {"*.js": texts.in_script}),
    ):
        found = {"": f"Content-Type: text/plain; charset=UTF-8\nPlural-Forms: {RULE}\n"}
        for pattern, read in kinds.items():
            for path in OURS.rglob(pattern):
                if INCLUDED in path.parents or "vendor" in path.parts:
                    continue
                for _where, text in read(path.read_text(encoding="utf-8"), path.name):
                    key = f"{text.context}\x04{text.one}" if text.context else text.one
                    said = "\0".join(_marked(one, "⟦⟧") for one in (text.one, text.many) if one)
                    found[f"{key}\0{text.many}" if text.many else key] = said
        (LOCALE / "LC_MESSAGES").mkdir(parents=True, exist_ok=True)
        (LOCALE / "LC_MESSAGES" / f"{domain}.mo").write_bytes(_compiled(found))


def _of_packages() -> None:
    for section, main in checking.SECTIONS.items():
        for folder in (path for path in (INCLUDED / section).iterdir() if path.is_dir()):
            every = [text for text, _places in texts.of(folder, checking.read(folder / main), main).values()]
            entries = [
                po.Entry(
                    text.one, text.many, text.context, [_marked(one, "⟪⟫") for one in (text.one, text.many) if one]
                )
                for text in every
            ]
            header = po.Entry("", said=[f"Content-Type: text/plain; charset=UTF-8\nPlural-Forms: {RULE}\n"])
            (folder / "locale").mkdir(exist_ok=True)
            content = "\n".join(map(po.written, [header, *entries]))
            (folder / "locale" / f"{LANGUAGE}.po").write_text(content, encoding="utf-8")


def remove() -> None:
    shutil.rmtree(LOCALE, ignore_errors=True)
    for path in INCLUDED.glob(f"*/*/locale/{LANGUAGE}.po"):
        path.unlink()
        if not any(path.parent.iterdir()):
            path.parent.rmdir()


if __name__ == "__main__":
    remove()
    if "--remove" not in sys.argv:
        _ours()
        _of_packages()
