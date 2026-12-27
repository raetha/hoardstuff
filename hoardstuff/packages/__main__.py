"""Checks packages: see checking.py."""

import sys
from pathlib import Path

from . import checking


def main(folders: list[str]) -> int:
    """Says of each package whether it can be used. 1 when one can't."""
    failed = False
    for name in folders:
        folder = Path(name).resolve()
        inside = [
            path for section in checking.SECTIONS for path in sorted((folder / section).glob("*")) if path.is_dir()
        ]
        for package in inside or [folder]:
            section = next((one for one, file in checking.SECTIONS.items() if (package / file).exists()), None)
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
    if len(sys.argv) < 2:
        sys.exit("Say which folder: that of a package, or one with a folder “collections” or “themes” in it.")
    sys.exit(main(sys.argv[1:]))
