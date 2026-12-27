import os

VERSION = "0.1.0"
# A test image says which build it is; a release says its version.
BUILD = os.environ.get("HOARDSTUFF_BUILD") or VERSION
TESTS = "-dev." in BUILD  # a test build, which gets the marketplace's test versions
