"""What the marketplace signs: each package, and the list of all of them.

A package comes with `signed.json`, which names it, its version and the fingerprint of every file in it, and
`signed.sig`, the signature of that. So one can be checked again whenever HoardStuff starts, without the list and
without internet, and nobody can change a file of it or give an old one another number. The key for signing is only
known to the marketplace's workflow. See "The marketplace" in docs/architecture.md."""

import base64
import hashlib
import json
from pathlib import Path

from hoardstuff import TESTS

# The other halves of the keys that the marketplace signs with. The first is in use; another can be here before it is,
# so that servers know it by then.
KEYS: tuple[str, ...] = ("kWoOiRUAl/p16DIpTx0Eo6i2IQAb7A4/B5ZzdDZzUYM=",)
# Those of its test versions, which only a test build of HoardStuff believes. So what is on the marketplace's `dev`, and
# that nobody has released yet, can't run anywhere else.
TEST_KEYS: tuple[str, ...] = ("oVVJYtBVRhhleb0W5pq1/aabxTb207uAsa7puW7WvD0=",)

SIGNED, SIGNATURE = "signed.json", "signed.sig"
PACKAGE, LIST = b"hoardstuff package\n", b"hoardstuff list\n"  # so that one is never taken for the other


class NotSigned(Exception):
    """It isn't from the marketplace, or someone changed it since."""


def fingerprints(folder: Path) -> dict[str, str]:
    return {
        path.relative_to(folder).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(folder.rglob("*"))
        if path.is_file() and "__pycache__" not in path.parts
    }


def statement(section: str, spec: dict, folder: Path) -> bytes:
    """What signed.json says of a package."""
    says = {"section": section, "package": spec["package"], "version": spec["version"], "files": fingerprints(folder)}
    return json.dumps(says, indent=1).encode()


def sign(what: bytes, content: bytes, key: str) -> bytes:
    from cryptography.hazmat.primitives.serialization import load_pem_private_key

    return base64.b64encode(load_pem_private_key(key.encode(), None).sign(what + content))


def trusted() -> tuple[str, ...]:
    return KEYS + TEST_KEYS if TESTS else KEYS


def check(what: bytes, content: bytes, signature: bytes, keys: tuple[str, ...] | None = None) -> None:
    """Raises NotSigned, unless the marketplace signed it, with one of *keys* if those are given."""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    for key in trusted() if keys is None else keys:
        try:
            Ed25519PublicKey.from_public_bytes(base64.b64decode(key)).verify(
                base64.b64decode(signature.strip(), validate=True), what + content
            )
            return
        except InvalidSignature, ValueError:
            continue
    raise NotSigned("The marketplace didn't sign it.")


def check_package(folder: Path, section: str, key: str, version: str) -> None:
    """Raises NotSigned, unless what is in *folder* is what the marketplace signed, down to each file."""
    try:
        says, signature = ((folder / name).read_bytes() for name in (SIGNED, SIGNATURE))
    except OSError as exc:
        raise NotSigned("It isn't signed.") from exc
    check(PACKAGE, says, signature)
    said = json.loads(says)
    if [said["section"], said["package"], said["version"]] != [section, key, version]:
        raise NotSigned("It is signed as another package.")
    if said["files"] != fingerprints(folder / section / key):
        raise NotSigned("It was changed after it was signed.")
