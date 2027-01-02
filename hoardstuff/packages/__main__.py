"""Checks packages: see checking.py. With --language it writes their files for translators: see texts.py."""

import argparse
import sys
from pathlib import Path

from . import checking, po, texts


def _packages(name: str) -> tuple[list[Path], list[Path]]:
    """Those in a folder, or the folder as the only one."""
    folder = Path(name).resolve()
    inside = [path for section in checking.SECTIONS for path in sorted((folder / section).glob("*")) if path.is_dir()]
    return inside, inside or [folder]


def _section(package: Path) -> str | None:
    return next((one for one, file in checking.SECTIONS.items() if (package / file).exists()), None)


def translate(folders: list[str], languages: list[str]) -> int:
    """Writes the files for translators of each package. Without a language, it renews those that are there."""
    failed = False
    for package in (package for name in folders for package in _packages(name)[1]):
        main = checking.SECTIONS[_section(package) or "collections"]
        for language in languages or sorted(path.stem for path in (package / "locale").glob("*.po")):
            try:
                total, done = texts.write(package, checking.read(package / main), main, language)
            except (OSError, SyntaxError, ValueError, LookupError, TypeError, AttributeError) as exc:
                failed = True
                print(f"{package.name}, {language}: {exc}")
            else:
                print(f"{package.name}, {language}: {done} of {total} texts are translated.")
    return int(failed)


def main(folders: list[str]) -> int:
    """Says of each package whether it can be used. 1 when one can't."""
    failed = False
    for name in folders:
        inside, packages = _packages(name)
        for package in packages:
            section = _section(package)
            try:
                spec, _ = checking.look(package, section or "collections")
                type_ = package.parent / str(spec.get("of")) / checking.SECTIONS["collections"]
                if "of" in spec and (wrong := checking.beside_its_type(spec, type_.exists() and checking.read(type_))):
                    raise checking.Problems(wrong)
                # Among packages of which some are plugins, a name that none of them has is most likely a mistake.
                there = {path.name for path in (package.parent.parent / "features").glob("*")}
                if inside and there and (odd := sorted(spec.get("plugins", {}).keys() - there)):
                    raise checking.Problems([f"There is no plugin “{name}” beside it." for name in odd])
            except checking.Problems as exc:
                failed = True
                print(f"{package.name}:", *(f"  - {problem}" for problem in exc.found), sep="\n")
            else:
                print(f"{package.name} {spec['version']} is fine.")
    return int(failed)


if __name__ == "__main__":
    asked = argparse.ArgumentParser(prog="python -m hoardstuff.packages", description="Checks packages.")
    asked.add_argument("folders", nargs="+", help="that of a package, or one with a folder such as “themes” in it")
    asked.add_argument(
        "--language", nargs="?", action="append", const="", metavar="de",
        help="write the file to translate into this one, or without a code renew those that are there",
    )  # fmt: skip
    given = asked.parse_args()
    asked_for = [one for one in given.language or () if one]
    if odd := [one for one in asked_for if not po.LANGUAGE.fullmatch(one) or one == "en"]:
        asked.error(f"{odd[0]} isn't another language, such as de or pt-br.")
    sys.exit(main(given.folders) if given.language is None else translate(given.folders, asked_for))
