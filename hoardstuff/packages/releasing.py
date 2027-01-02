"""Makes a release of the marketplace: a zip file of each new version, and the list of everything, all signed.

    python -m hoardstuff.packages.releasing ../marketplace out/ --number 12 [--before list.txt]

The marketplace's workflow runs this, with the key in SIGNING_KEY. *out* then has what goes into the release. A version
that was released before isn't made again: its file stays in the release it came with. --number goes up each time, and
names the release.

With --test it makes test versions instead, of everything that changed since the last ones, signed with another key:
1.0.1-dev.2612271430 is 1.0.1 as it was at that minute, in UTC. They all go in one release, "testing", and only test
builds of HoardStuff look there. --all makes one of every package, changed or not."""

import argparse
import contextlib
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from datetime import UTC, datetime
from pathlib import Path

from . import checking, icons, installed, po, signing, texts

HOME = "https://github.com/raetha/hoardstuff-marketplace/releases/download"
TESTING = "testing"  # the release with the test versions


def changed_at(folder: Path) -> str:
    """The minute of the last commit that touched a folder, in UTC, as a number that only goes up."""
    asked = ["git", "-C", folder, "log", "-1", "--format=%ct", "--", "."]
    when = subprocess.run(asked, check=True, capture_output=True, text=True).stdout.strip()
    return datetime.fromtimestamp(int(when), UTC).strftime("%y%m%d%H%M")


@contextlib.contextmanager
def _numbered(section: str, folder: Path, spec: dict):
    """A copy of a package with the version that *spec* says."""
    with tempfile.TemporaryDirectory() as away:
        copy = shutil.copytree(folder, Path(away) / folder.name, ignore=shutil.ignore_patterns("__pycache__"))
        (copy / checking.SECTIONS[section]).write_text(json.dumps(spec, indent=2, ensure_ascii=False) + "\n", "utf-8")
        yield copy


def _keys(section: str, spec: dict) -> list[str]:
    """The names that are stored with what people have, which a later version can never drop."""
    if section == "features":
        return sorted(spec.get("keeps", {}))
    return sorted(field["key"] for field in spec.get("fields", ())) if section == "collections" else []


def _shown(section: str, spec: dict) -> dict:
    """What the pages of HoardStuff say about a package that isn't there yet."""
    if section != "collections":
        return {name: value for name, value in spec.items() if name not in checking.ABOUT_IT}
    # The last two are for the scanner, which suggests a type that isn't there for what someone holds in front of it.
    names = ("package", "version", "name", "about", "of", "lookup", "sold_as", "looks_like")
    said = {name: spec[name] for name in names if name in spec}
    return said | {"plugins": {key: {} for key in spec.get("plugins", {})}}


def _in_languages(shown: dict, locale: dict[str, po.Catalog]) -> dict[str, dict[str, str]]:
    """What the list says of a package in other languages, so that people can read it before the package is there."""
    words = sorted(texts.words_of(shown))
    found = {code: {word: said for word in words if (said := one.get(word))} for code, one in locale.items()}
    return {code: said for code, said in found.items() if said}


def _said(section: str, folder: Path, spec: dict, locale: dict, versions: list[dict], **more) -> dict:
    """What the list says of a package."""
    said = {"section": section, "spec": _shown(section, spec), **more, "versions": versions}
    if found := _in_languages(said["spec"], locale):
        said["locale"] = found
    return said | ({"icon": icon} if (icon := icons.read(folder)) else {})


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


def _entry(to: Path, release: int | str, spec: dict, mark: str) -> dict:
    """What the list says of one version."""
    one = {
        "version": spec["version"],
        "address": f"{HOME}/{release}/{to.name}",
        "size": to.stat().st_size,
        "mark": mark,
    }
    return one | {what: spec[what] for what in checking.ABOUT_IT if what in spec}


def test(
    source: Path, out: Path, number: int, key: str, before: dict | None = None, when=changed_at, every=False
) -> list[str]:
    """Fills *out* with a test version of each package that changed, and says which. The last few of each stay.

    With *every*, it makes one of those that didn't change too."""
    known, packages, new = (before or {}).get("packages", {}), {}, []
    out.mkdir(parents=True, exist_ok=True)
    for section, folder in _folders(source):
        spec, locale = checking.look(folder, section)
        name = spec["package"]
        mark = hashlib.sha256(json.dumps(signing.fingerprints(folder)).encode()).hexdigest()
        versions = known.get(name, {}).get("versions", [])
        if versions and versions[0]["mark"] == mark and not every:
            spec = spec | {"version": versions[0]["version"]}
        else:
            last = int(versions[0]["version"].partition("-dev.")[2]) if versions else 0
            spec = spec | {"version": f"{spec['version']}-dev.{max(int(when(folder)), last + 1)}"}
            to = out / f"{name}-{spec['version']}.zip"
            with _numbered(section, folder, spec) as copy:
                _pack(section, copy, spec, to, key)
            versions = [_entry(to, TESTING, spec, mark), *versions][: installed.KEPT]
            new.append(f"{spec['name']} {spec['version']}")
        packages[name] = _said(section, folder, spec, locale, versions)
    _write_list(out, number, packages, key)
    return new


def _folders(source: Path) -> list[tuple[str, Path]]:
    found = [(section, path) for section in checking.SECTIONS for path in sorted((source / section).glob("*"))]
    return [(section, path) for section, path in found if path.is_dir()]


def _write_list(out: Path, number: int, packages: dict, key: str) -> None:
    made = datetime.now(UTC).isoformat(timespec="seconds")
    said = json.dumps({"format": 1, "number": number, "made": made, "packages": packages}).encode()
    (out / "list.txt").write_bytes(signing.sign(signing.LIST, said, key) + b"\n" + said)


def release(source: Path, out: Path, number: int, key: str, before: dict | None = None) -> list[str]:
    """Fills *out*, and says what is new. Raises Problems when something can't be released."""
    known, packages, new, wrong = (before or {}).get("packages", {}), {}, [], []
    out.mkdir(parents=True, exist_ok=True)
    for section, folder in _folders(source):
        spec, locale = checking.look(folder, section)
        name, version, old = spec["package"], spec["version"], known.get(folder.name, {})
        mark = hashlib.sha256(json.dumps(signing.fingerprints(folder)).encode()).hexdigest()
        versions, keys = old.get("versions", []), _keys(section, spec)
        if name in packages or old and old["section"] != section:
            wrong.append(f"{name}: there is another package with that name.")
        elif not checking.RELEASE.fullmatch(version):
            wrong.append(f"{name}: a version to release is three numbers, such as 1.0.0.")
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
            versions = [_entry(to, number, spec, mark), *versions]
            new.append(f"{spec['name']} {version}" + (f": {spec['changes']}" if "changes" in spec else ""))
        packages[name] = _said(section, folder, spec, locale, versions, keys=keys)
    if wrong:
        raise checking.Problems(wrong)
    _write_list(out, number, packages, key)
    return new


def main() -> None:
    asked = argparse.ArgumentParser(description="Makes a release of the marketplace.")
    asked.add_argument("source", type=Path)
    asked.add_argument("out", type=Path)
    asked.add_argument("--number", type=int, required=True)
    asked.add_argument("--before", type=Path)
    asked.add_argument("--test", action="store_true", help="make test versions, signed with the key for those")
    asked.add_argument("--all", action="store_true", help="with --test: also of what didn't change")
    asked.add_argument("--trial", action="store_true", help="with a key that HoardStuff doesn't know")
    given = asked.parse_args()
    before = json.loads(given.before.read_bytes().partition(b"\n")[2]) if given.before else None
    if before and before["number"] >= given.number:
        sys.exit(f"The last release is number {before['number']}.")
    if given.all and not given.test:
        asked.error("--all is only for test versions: a version that was released is never made again.")
    print("Signed with", signing.other_half(os.environ["SIGNING_KEY"]), file=sys.stderr)  # no secret: it goes in KEYS
    try:
        key = os.environ["SIGNING_KEY"]
        if given.test:
            new = test(given.source, given.out, given.number, key, before, every=given.all)
        else:
            new = release(given.source, given.out, given.number, key, before)
        if not given.trial:  # a key that no HoardStuff knows would make a release that none can use
            signature, _line, said = (given.out / "list.txt").read_bytes().partition(b"\n")
            signing.check(signing.LIST, said, signature, signing.TEST_KEYS if given.test else signing.KEYS)
    except checking.Problems as exc:
        sys.exit("\n".join(exc.found))
    except signing.NotSigned:
        name = "TEST_KEYS" if given.test else "KEYS"
        sys.exit(f"HoardStuff doesn't know this key. Its other half goes in {name} in hoardstuff/packages/signing.py.")
    print("\n".join(f"- {one}" for one in new) or "Nothing is new.")


if __name__ == "__main__":
    main()
