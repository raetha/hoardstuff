"""The certificate HoardStuff serves HTTPS with.

It is one file in the data folder with the certificates and then the key, so that replacing it can't
leave a key and a certificate that don't belong together. HOARDSTUFF_CERT_FILE and HOARDSTUFF_KEY_FILE
name files kept up to date by something else instead. Every worker process notices a new file by itself.
"""

import ipaddress
import json
import logging
import os
import ssl
import tempfile
import threading
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    NoEncryption,
    PrivateFormat,
    PublicFormat,
    load_pem_private_key,
)
from django.conf import settings
from django.utils.formats import date_format
from django.utils.translation import gettext as _

log = logging.getLogger(__name__)

UPLOADED, LETS_ENCRYPT = "uploaded", "lets_encrypt"


class Unusable(Exception):
    """What was given can't be used as a certificate. The message is shown to the person."""


def folder() -> Path:
    return settings.DATA_DIR / "tls"


def saved() -> Path:
    return folder() / "certificate.pem"


def outside() -> bool:
    """Whether the container's settings name the files, so nothing can be changed in the browser."""
    return bool(os.environ.get("HOARDSTUFF_CERT_FILE"))


def files() -> tuple[Path, Path]:
    if outside():
        certificate = Path(os.environ["HOARDSTUFF_CERT_FILE"])
        return certificate, Path(os.environ.get("HOARDSTUFF_KEY_FILE") or certificate)
    return saved(), saved()


def write(path: Path, content: bytes) -> None:
    """Puts a private file in place at once, so nobody reads half of one."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    handle, name = tempfile.mkstemp(dir=path.parent)  # only this user can read it
    try:
        with os.fdopen(handle, "wb") as out:
            out.write(content)
        os.replace(name, path)
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise


# ---- looking at one


@dataclass(frozen=True)
class Details:
    names: tuple[str, ...]
    start: datetime
    end: datetime

    @property
    def expired(self) -> bool:
        return self.end <= datetime.now(UTC)

    def covers(self, host: str) -> bool:
        host = host.lower().strip("[]")
        return any(
            name == host or (name.startswith("*.") and "." in host and name[2:] == host.split(".", 1)[1])
            for name in self.names
        )


def _details(certificate: x509.Certificate) -> Details:
    try:
        names = certificate.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        found = [name.lower() for name in names.get_values_for_type(x509.DNSName)]
        found += [str(ipaddress.ip_address(ip)) for ip in names.get_values_for_type(x509.IPAddress)]
    except x509.ExtensionNotFound:
        found = []
    return Details(tuple(found), certificate.not_valid_before_utc, certificate.not_valid_after_utc)


def current() -> Details | None:
    """The certificate being served, or None. It is the first in its file."""
    try:
        return _details(x509.load_pem_x509_certificate(files()[0].read_bytes()))
    except OSError, ValueError:
        return None


def check(certificates: bytes, key: bytes) -> tuple[bytes, Details]:
    """One file's worth of certificate and key, in the order servers need, once they are proven to work."""
    try:
        chain = x509.load_pem_x509_certificates(certificates)
    except ValueError as error:
        raise Unusable(
            _("The certificate can't be read. It must be a PEM file, which starts with -----BEGIN CERTIFICATE-----.")
        ) from error
    try:
        private = load_pem_private_key(key, password=None)
        public = private.public_key().public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)
    except TypeError as error:
        raise Unusable(_("The key is protected by a password. Remove that first, then upload it again.")) from error
    except Exception as error:  # unreadable, or a kind of key that can't be used
        raise Unusable(_("The key can't be read. It must be a PEM file with an RSA or elliptic curve key.")) from error

    def fits(certificate) -> bool:
        return certificate.public_key().public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo) == public

    own = next((certificate for certificate in chain if fits(certificate)), None)
    if own is None:
        raise Unusable(_("The key belongs to another certificate."))
    details = _details(own)
    if details.expired:
        raise Unusable(_("This certificate ran out on %(end)s.") % {"end": date_format(details.end)})
    if not details.names:
        raise Unusable(_("This certificate doesn't name any address, so browsers would refuse it."))
    ordered = [own, *(certificate for certificate in chain if certificate != own)]
    content = b"".join(certificate.public_bytes(Encoding.PEM) for certificate in ordered)
    content += private.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption())
    with tempfile.NamedTemporaryFile() as trial:
        trial.write(content)
        trial.flush()
        try:
            _context(Path(trial.name), Path(trial.name))
        except (ssl.SSLError, OSError) as error:
            raise Unusable(_("This certificate can't be used: its key may be too short or of an old kind.")) from error
    return content, details


def save(certificates: bytes, key: bytes, source: str) -> Details:
    content, details = check(certificates, key)
    write(saved(), content)
    note(source=source, error="", asked=0)
    return details


def remove() -> None:
    saved().unlink(missing_ok=True)
    note(source="", error="", asked=0)


# ---- what happened, shared between worker processes


def state() -> dict:
    """source (where the certificate came from), error (Let's Encrypt's last one), tried and asked (when)."""
    try:
        return json.loads((folder() / "state.json").read_text())
    except OSError, ValueError:
        return {}


def note(**changes) -> None:
    write(folder() / "state.json", json.dumps({**state(), **changes}).encode())


# ---- serving


def _context(certificate: Path, key: Path) -> ssl.SSLContext:
    context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    # Every browser since 2020 knows it. How keys are agreed on stays OpenSSL's choice: from 3.5 on, which the image
    # has, it takes the post-quantum way (X25519MLKEM768) with every browser that can, and X25519 with the others.
    context.minimum_version = ssl.TLSVersion.TLSv1_3
    context.load_cert_chain(certificate, key)
    return context


_lock = threading.Lock()
_held: ssl.SSLContext | None = None
_seen: tuple = ()


def context() -> ssl.SSLContext | None:
    """What to serve HTTPS with. Reads the files again when they changed, and keeps the last good ones."""
    global _held, _seen
    paths = files()
    try:
        seen = tuple((str(path), (s := path.stat()).st_ino, s.st_mtime_ns, s.st_size) for path in paths)
    except OSError as error:
        if outside() and _seen != (str(error),):
            log.error("Can't read the certificate: %s", error)
            _seen = (str(error),)
        if not outside():
            _held, _seen = None, ()
        return _held
    with _lock:
        if seen != _seen:
            _seen = seen
            try:
                _held = _context(*paths)
                log.info("Serving https with the certificate in %s", paths[0])
            except (ssl.SSLError, OSError) as error:
                log.error("Can't use the certificate in %s: %s", paths[0], error)
        return _held
