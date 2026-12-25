"""Locks a backup with a password, and opens one again.

A locked file is in the age format (https://age-encryption.org/v1), so that a backup can also be opened without
HoardStuff, by anything that knows it: age -d backup.zip.age > backup.zip"""

import hashlib
import hmac
import os
import re
from base64 import b64decode, b64encode
from collections.abc import Iterable, Iterator
from typing import BinaryIO

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
from django.utils.translation import gettext as _

from . import Failed

ENDING = ".age"
FIRST_LINE = b"age-encryption.org/v1\n"
STEP = 64 * 1024
TAG = 16
# How much work each guess at the password is: 2^17 takes 128 MB and about half a second.
WORK = 17
MOST_WORK = 18  # what age itself uses. More would let a file take all the memory there is.
HEADER = re.compile(
    rb"age-encryption\.org/v1\n-> scrypt ([A-Za-z0-9+/]{22}) ([1-9][0-9]?)\n"
    rb"([A-Za-z0-9+/]{43})\n--- ([A-Za-z0-9+/]{43})\n"
)
LONGEST_HEADER = 512


class WrongPassword(Failed):
    pass


def _encode(some: bytes) -> bytes:
    return b64encode(some).rstrip(b"=")


def _decode(some: bytes) -> bytes:
    return b64decode(some + b"=" * (-len(some) % 4))


def _wrapping_key(password: str, salt: bytes, work: int) -> bytes:
    salt = b"age-encryption.org/v1/scrypt" + salt
    return Scrypt(salt=salt, length=32, n=1 << work, r=8, p=1).derive(password.encode())


def _derived(key: bytes, salt: bytes, purpose: bytes) -> bytes:
    return HKDF(algorithm=SHA256(), length=32, salt=salt, info=purpose).derive(key)


def _mac(key: bytes, header: bytes) -> bytes:
    return hmac.digest(_derived(key, b"", b"header"), header, hashlib.sha256)


def _nonce(number: int, last: bool) -> bytes:
    return number.to_bytes(11) + bytes([last])


def lock(content: Iterable[bytes], password: str) -> Iterator[bytes]:
    """The same content, locked, while it is still being made."""
    key, salt = os.urandom(16), os.urandom(16)
    wrapped = ChaCha20Poly1305(_wrapping_key(password, salt, WORK)).encrypt(bytes(12), key, None)
    header = FIRST_LINE + b"-> scrypt %s %d\n%s\n---" % (_encode(salt), WORK, _encode(wrapped))
    start = os.urandom(16)
    yield header + b" " + _encode(_mac(key, header)) + b"\n" + start

    cipher = ChaCha20Poly1305(_derived(key, start, b"payload"))
    waiting, number = bytearray(), 0
    for some in content:
        waiting += some
        while len(waiting) > STEP:  # not at exactly one step, which may be the last
            yield cipher.encrypt(_nonce(number, False), bytes(waiting[:STEP]), None)
            del waiting[:STEP]
            number += 1
    yield cipher.encrypt(_nonce(number, True), bytes(waiting), None)


def is_locked(file: BinaryIO) -> bool:
    file.seek(0)
    return file.read(len(FIRST_LINE)) == FIRST_LINE


def key_of(file: BinaryIO, password: str) -> bytes:
    """What the content is locked with. Leaves the file where the content starts."""
    file.seek(0)
    header = HEADER.match(file.read(LONGEST_HEADER))
    if not header:
        raise Failed(_("This file isn't locked with a password in a way that HoardStuff knows."))
    salt, work, wrapped, mac = header.groups()
    if int(work) > MOST_WORK:
        raise Failed(_("Opening this file takes more memory than HoardStuff may use. Unlock it with age first."))
    try:
        key = ChaCha20Poly1305(_wrapping_key(password, _decode(salt), int(work))).decrypt(
            bytes(12), _decode(wrapped), None
        )
    except InvalidTag:
        raise WrongPassword(_("That isn't the password of this backup.")) from None
    signed = header[0][: header.start(4) - 1]
    if len(key) != 16 or not hmac.compare_digest(_mac(key, signed), _decode(mac)):
        raise Failed(_("This file is damaged."))
    file.seek(header.end())
    return key


def unlock(file: BinaryIO, password: str) -> Iterator[bytes]:
    """The content of a locked file. Failed when anything in it was changed, or when its end is missing."""
    key = key_of(file, password)
    cipher = ChaCha20Poly1305(_derived(key, file.read(16), b"payload"))
    number, some = 0, file.read(STEP + TAG)
    while True:
        after = file.read(STEP + TAG)
        try:
            content = cipher.decrypt(_nonce(number, not after), some, None)
        except InvalidTag:
            raise Failed(_("This file is damaged, or part of it is missing.")) from None
        yield content
        if not after:
            return
        number, some = number + 1, after
