"""Shows the other half of a key that signs, as it goes in KEYS in signing.py. It is no secret.

python -m hoardstuff.packages.other_half < signing.pem"""

import sys

from .signing import other_half

if __name__ == "__main__":
    print(other_half(sys.stdin.read()))
