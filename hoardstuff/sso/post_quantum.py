"""ML-DSA for tokens (RFC 9964), which PyJWT doesn't know yet. A quantum computer can't forge these signatures."""

import jwt
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric import mldsa
from jwt.utils import base64url_decode

KINDS = {
    "ML-DSA-44": mldsa.MLDSA44PublicKey,
    "ML-DSA-65": mldsa.MLDSA65PublicKey,
    "ML-DSA-87": mldsa.MLDSA87PublicKey,
}


class Signature(jwt.algorithms.Algorithm):
    """One of the kinds. It only checks: HoardStuff signs nothing with it."""

    def __init__(self, name: str):
        self.name = name

    def prepare_key(self, key: dict):
        """Takes the key as the service publishes it, which also says what it is for."""
        if key.get("kty") != "AKP" or key.get("alg") != self.name:
            raise jwt.InvalidKeyError("the key is of another kind")
        return KINDS[self.name].from_public_bytes(base64url_decode(key["pub"]))

    def verify(self, msg: bytes, key, sig: bytes) -> bool:
        try:
            key.verify(sig, msg)
            return True
        except InvalidSignature:
            return False

    def sign(self, msg: bytes, key) -> bytes:
        raise NotImplementedError

    @staticmethod
    def to_jwk(key_obj, as_dict=False):
        raise NotImplementedError

    @staticmethod
    def from_jwk(jwk):
        raise NotImplementedError


# Fails once PyJWT knows them by itself. Then this file can go.
for name in KINDS:
    jwt.register_algorithm(name, Signature(name))
