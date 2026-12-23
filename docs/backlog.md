# Backlog

Known work for later, most useful first within each group.

## Next for home use

- Check TMDB, BoardGameGeek and Google Books against their live services. `scripts/check_sources.py` asks them once it has their keys; the others are checked weekly.
- Scan with a phone's camera. Browsers only allow it over HTTPS, and Safari needs a bundled barcode reader.
- Lending: who has it and since when; later, requests between accounts, sent to the thing's owner.
- The import screen for the files `hoardstuff/importing` reads, then syncing with other trackers. What each service allows, and the order to build in, is in `docs/integrations.md`.
- Export as CSV and other formats.
- Move or change several things at once, and move things between types.
- Take your things with you when you leave a shared collection. They now stay, and the collection's owner is told.
- Let members of a shared collection say where a thing is now, even when it isn't theirs.
- Built-in types for video games, Lego kits, coins and stamps, with their own sources.
- A setting that makes two-step sign-in a must for everyone, or for those who run the server.
- A wish list, kept apart from what you own.
- Discogs as a second source for music, for pressings MusicBrainz doesn't have.
- TMDB's and BoardGameGeek's logos where their terms ask for them. The footer credits them in text for now.
- What is missing from a series, from the sources that know all of it (TMDB, Wikidata).
- Interface translations. All text is in the templates and Python code, not yet marked for translation.
- A monthly rebuild of the released image, as in raetha/wyzesense2mqtt, once there is a release.
- Python 3.15, once Django and every dependency support it.

## For a public site

- Authenticator keys encrypted with a key kept apart from the database.
- Email: confirming addresses and resetting passwords.
- Inviting to groups and collections by username or link, with a yes from the person invited. Sharing now lists everyone on the server.
- Types visible only to their maker and the people who share a collection. They are now visible to the whole server.
- Listed public collections (now only by link), following, comments, loan and borrow requests.
- Limits per account on storage and lookups.
- Full-text search in PostgreSQL. Searching now reads each item's text, which is fine for thousands.
- Commercial agreements with TMDB and BoardGameGeek.

## Set aside

- Mixed collections with several types: every page would need to handle several sets of fields. Make one collection per type instead.
