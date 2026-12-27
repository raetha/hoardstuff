"""Makes a release of the marketplace: a zip file of each new version, and the list of everything, all signed.

    python -m hoardstuff.packages.releasing ../marketplace out/ --number 12 [--before list.txt]

The marketplace's workflow runs this, with the key in SIGNING_KEY. *out* then has what goes into the release. A version
that was released before isn't made again: its file stays in the release it came with. --number goes up each time, and
names the release."""

import argparse
import hashlib
import json
import os
import sys
import zipfile
from datetime import UTC, datetime
from pathlib import Path

from . import checking, installed, signing

HOME = "https://github.com/raetha/hoardstuff-marketplace/releases/download"


def _keys(section: str, spec: dict) -> list[str]:
    """The names that are stored with what people have, which a later version can never drop."""
    if section == "features":
        return sorted(spec.get("keeps", {}))
    return sorted(field["key"] for field in spec.get("fields", ())) if section == "collections" else []


def _shown(section: str, spec: dict) -> dict:
    """What the pages of HoardStuff say about a package that isn't there yet."""
    if section != "collections":
        return {name: value for name, value in spec.items() if name not in checking.ABOUT_IT}
    said = {name: spec[name] for name in ("package", "version", "name", "about", "of", "lookup") if name in spec}
    return said | {"plugins": {key: {} for key in spec.get("plugins", {})}}


def _pack(section: str, folder: Path, spec: dict, to: Path, key: str) -> None:
    says = signing.statement(section, spec, folder)
    # The same files always give the same zip file, whenever and wherever it is made.
    with zipfile.ZipFile(to, "w", zipfile.ZIP_DEFLATED) as file:

        def put(name: str, content: bytes) -> None:
            file.writestr(zipfile.ZipInfo(name), content, zipfile.ZIP_DEFLATED)

        put(signing.SIGNED, says)
        put(signing.SIGNATURE, signing.sign(signing.PACKAGE, says, key))
        for name in signing.fingerprints(folder):
            put(f"{section}/{spec['package']}/{name}", (folder / name).read_bytes())


def release(source: Path, out: Path, number: int, key: str, before: dict | None = None) -> list[str]:
    """Fills *out*, and says what is new. Raises Problems when something can't be released."""
    known, packages, new, wrong = (before or {}).get("packages", {}), {}, [], []
    out.mkdir(parents=True, exist_ok=True)
    folders = [(section, path) for section in checking.SECTIONS for path in sorted((source / section).glob("*"))]
    for section, folder in ((section, path) for section, path in folders if path.is_dir()):
        spec, _locale = checking.look(folder, section)
        name, version, old = spec["package"], spec["version"], known.get(folder.name, {})
        mark = hashlib.sha256(json.dumps(signing.fingerprints(folder)).encode()).hexdigest()
        versions, keys = old.get("versions", []), _keys(section, spec)
        if name in packages or old and old["section"] != section:
            wrong.append(f"{name}: there is another package with that name.")
        elif same := next((one for one in versions if one["version"] == version), None):
            if same["mark"] != mark:
                wrong.append(f"{name}: it changed, so its version has to go up.")
        elif versions and installed.number(version) < max(installed.number(one["version"]) for one in versions):
            wrong.append(f"{name}: version {version} is lower than one that is out.")
        elif lost := {*old.get("keys", ())} - {*keys}:
            wrong.append(f"{name}: {', '.join(sorted(lost))} can't be dropped or renamed, since people have it stored.")
        else:
            to = out / f"{name}-{version}.zip"
            _pack(section, folder, spec, to, key)
            one = {"version": version, "address": f"{HOME}/{number}/{to.name}", "size": to.stat().st_size, "mark": mark}
            versions = [one | {what: spec[what] for what in checking.ABOUT_IT if what in spec}, *versions]
            new.append(f"{spec['name']} {version}" + (f": {spec['changes']}" if "changes" in spec else ""))
        packages[name] = {"section": section, "spec": _shown(section, spec), "keys": keys, "versions": versions}
    if wrong:
        raise checking.Problems(wrong)
    made = datetime.now(UTC).isoformat(timespec="seconds")
    said = json.dumps({"format": 1, "number": number, "made": made, "packages": packages}).encode()
    (out / "list.txt").write_bytes(signing.sign(signing.LIST, said, key) + b"\n" + said)
    return new


def main() -> None:
    asked = argparse.ArgumentParser(description="Makes a release of the marketplace.")
    asked.add_argument("source", type=Path)
    asked.add_argument("out", type=Path)
    asked.add_argument("--number", type=int, required=True)
    asked.add_argument("--before", type=Path)
    asked.add_argument("--trial", action="store_true", help="with a key that HoardStuff doesn't know")
    given = asked.parse_args()
    before = json.loads(given.before.read_bytes().partition(b"\n")[2]) if given.before else None
    if before and before["number"] >= given.number:
        sys.exit(f"The last release is number {before['number']}.")
    try:
        new = release(given.source, given.out, given.number, os.environ["SIGNING_KEY"], before)
        if not given.trial:  # a key that no HoardStuff knows would make a release that none can use
            signature, _line, said = (given.out / "list.txt").read_bytes().partition(b"\n")
            signing.check(signing.LIST, said, signature)
    except checking.Problems as exc:
        sys.exit("\n".join(exc.found))
    except signing.NotSigned:
        sys.exit("HoardStuff doesn't know this key. Its other half goes in KEYS in hoardstuff/packages/signing.py.")
    print("\n".join(f"- {one}" for one in new) or "Nothing is new.")


if __name__ == "__main__":
    main()
