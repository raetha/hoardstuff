"""Keywords that a small model recognizes in pictures. It runs on the server itself, once an administrator asks for it.

They are kept apart from everything that people fill in, and never change any of that. What someone took away stays
away, whatever the model finds later. See "Keywords from pictures" in docs/architecture.md."""

from hoardstuff import siteconfig


def on() -> bool:
    return siteconfig.enabled("keywords")
