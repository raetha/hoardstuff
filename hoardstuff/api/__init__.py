"""HoardStuff for other programs, at /api/v1/: a phone app, Home Assistant, or a script of one's own.

    tokens.py       who a program is there for, and what it may do
    doors.py        what every address here has in common: reading the request, errors, and being described
    shapes.py       what the answers look like, for the description
    telling.py      a thing, a collection and so on as one person may see them
    reading.py      the addresses that only look
    describing.py   the description of all of it, in OpenAPI
    views.py        the page where someone makes a token

It is a second way in beside the pages, to the same rooms: who may see and change what is decided by the modules that
the pages ask too, never here. docs/architecture.md, "The API", has the reasons."""

NUMBER = 1  # in the address. Raised only for a change that breaks programs: adding something doesn't
ROOT = f"api/v{NUMBER}/"
