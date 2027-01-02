"""What the marketplace signs: each package, and the list of all of them.

A package comes with `signed.json`, which names it, its version and the fingerprint of every file in it, and
`signed.sig`, the signature of that. So one can be checked again whenever HoardStuff starts, without the list and
without internet, and nobody can change a file of it or give an old one another number. The key for signing is only
known to the marketplace's workflow. See "The marketplace" in docs/architecture.md.

Each signature is two: Ed25519, and ML-DSA-65, which a quantum computer can't forge either. Both have to be right, so
it holds for as long as one of them does. The marketplace keeps one key for both (`_pair`), and other_half.py shows
what goes in KEYS for it."""

import base64
import hashlib
import json
from pathlib import Path
from typing import NamedTuple

from hoardstuff import TESTS


class Key(NamedTuple):
    """The other half of a key."""

    ed25519: str
    # The SHA-256 of the one for ML-DSA. That one is long, so it comes with each signature. Empty for a key whose
    # ML-DSA half isn't known here yet: then only Ed25519 counts.
    ml_dsa: str = ""


# The other halves of the keys that the marketplace signs with. The first is in use; another can be here before it is,
# so that servers know it by then.
KEYS: tuple[Key, ...] = (Key("kWoOiRUAl/p16DIpTx0Eo6i2IQAb7A4/B5ZzdDZzUYM="),)
# Those of its test versions, which only a test build of HoardStuff believes. So what is on the marketplace's `dev`, and
# that nobody has released yet, can't run anywhere else.
TEST_KEYS: tuple[Key, ...] = (
    Key(
        "oVVJYtBVRhhleb0W5pq1/aabxTb207uAsa7puW7WvD0=",
        "a099897d8e7d2f5301b95b3603e750ef3b1ae05ced43d24b807517b61aa80e97",
    ),
)

SIGNED, SIGNATURE = "signed.json", "signed.sig"
PACKAGE, LIST = b"hoardstuff package\n", b"hoardstuff list\n"  # so that one is never taken for the other


class NotSigned(Exception):
    """It isn't from the marketplace, or someone changed it since."""


def fingerprints(folder: Path) -> dict[str, str]:
    """Without what Python compiled, which installed.forget_compiled takes away before any of it could run."""
    return {
        path.relative_to(folder).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(folder.rglob("*"))
        if path.is_file() and "__pycache__" not in path.parts
    }


def statement(section: str, spec: dict, folder: Path) -> bytes:
    """What signed.json says of a package."""
    says = {"section": section, "package": spec["package"], "version": spec["version"], "files": fingerprints(folder)}
    return json.dumps(says, indent=1).encode()


def _pair(pem: str):
    """The two private keys that one Ed25519 key stands for.

    The one for ML-DSA is worked out from the 32 random bytes of the other. Those can't be got from its public half,
    not even with a quantum computer: that finds the number which Ed25519 makes of them with SHA-512, and no more."""
    from cryptography.hazmat.primitives.asymmetric.mldsa import MLDSA65PrivateKey
    from cryptography.hazmat.primitives.hashes import SHA256
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    from cryptography.hazmat.primitives.serialization import load_pem_private_key

    ed25519 = load_pem_private_key(pem.encode(), None)
    seed = HKDF(SHA256(), 32, salt=None, info=b"hoardstuff: ml-dsa-65").derive(ed25519.private_bytes_raw())
    return ed25519, MLDSA65PrivateKey.from_seed_bytes(seed)


def other_half(pem: str) -> Key:
    """What goes in KEYS for a private key."""
    ed25519, ml_dsa = (key.public_key().public_bytes_raw() for key in _pair(pem))
    return Key(base64.b64encode(ed25519).decode(), hashlib.sha256(ml_dsa).hexdigest())


def sign(what: bytes, content: bytes, pem: str) -> bytes:
    """One line: the Ed25519 signature, the one of ML-DSA, and the public key that this one is checked with."""
    ed25519, ml_dsa = _pair(pem)
    parts = ed25519.sign(what + content), ml_dsa.sign(what + content), ml_dsa.public_key().public_bytes_raw()
    return b" ".join(base64.b64encode(part) for part in parts)


def trusted() -> tuple[str, ...]:
    return KEYS + TEST_KEYS if TESTS else KEYS


def check(what: bytes, content: bytes, signature: bytes, keys: tuple[Key, ...] | None = None) -> None:
    """Raises NotSigned, unless the marketplace signed it, with one of *keys* if those are given."""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    from cryptography.hazmat.primitives.asymmetric.mldsa import MLDSA65PublicKey

    try:
        first, *more = (base64.b64decode(part, validate=True) for part in signature.split())
    except ValueError as exc:
        raise NotSigned("Its signature can't be read.") from exc
    for key in trusted() if keys is None else keys:
        try:
            Ed25519PublicKey.from_public_bytes(base64.b64decode(key.ed25519)).verify(first, what + content)
            if key.ml_dsa:
                second, public = more
                if hashlib.sha256(public).hexdigest() != key.ml_dsa:
                    continue
                MLDSA65PublicKey.from_public_bytes(public).verify(second, what + content)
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
