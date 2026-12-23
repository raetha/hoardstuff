# Backlog

Known work for later, most useful first within each group.

## Next for home use

- Check TMDB, BoardGameGeek, IGDB and Google Books against their live services. `scripts/check_sources.py` asks them once it has their keys; the others are checked weekly.
- Lending: a setting for a collection whose things nobody should ask for, and asking for a thing that someone only sees in a shared list.
- A production client ID from Trakt, before the first release: the one in `trakt.py` works for at most 16 people. It needs the privacy policy on the website first.
- More services to sync with. They are plugins (`docs/plugins.md`). Which ones to add, what each allows and the order to build in is in `docs/integrations.md`.
- Bring the history, loans and people's own fields along when a JSON export is read back in. The rest, pictures included, already comes along.
- Change several things at once (putting them in a place works), and move things between types.
- Take your things with you when you leave a shared collection. They now stay, and the collection's owner is told.
- Let members of a shared collection say where a thing is now, even when it isn't theirs.
- Built-in types for Lego kits, collectible cards (Magic: The Gathering, Pokémon, baseball and other sports cards), stamps and coins, with their own sources. Services for each are in `docs/integrations.md`.
- Let's Encrypt without an open port 80, by adding a record at the domain's DNS provider (DNS-01). Each provider needs its own code, so perhaps as plugins.
- https for a home without a domain name: a certificate HoardStuff makes itself, which each device has to accept once.
- Let whoever runs the server delete someone else's account. People can delete their own; others can only be blocked.
- A setting that makes two-step sign-in a must for everyone, or for those who run the server.
- Wish lists in exports.
- Prices from Amazon on wish lists. Its Creators API needs the key of an Associates account with recent sales, so it could only be a key that a server's owner fills in.
- Lists that others can add to, such as what a family wants to watch next, and lists that fill themselves from a search.
- Discogs as a second source for music, for pressings MusicBrainz doesn't have.
- What a collection was worth over time. Only the last value and market price are kept.
- Market prices for books, music, films, board games and stamps. None of the services looked at has them on terms that fit (`docs/integrations.md`, "What things are worth").
- TMDB's and BoardGameGeek's logos where their terms ask for them. The footer credits them in text for now.
- What is missing from a series, from the sources that know all of it (TMDB, Wikidata).
- Interface translations. All text is in the templates and Python code, not yet marked for translation.

## For a public site

- Authenticator keys encrypted with a key kept apart from the database.
- Email: signing in to the mail server with OAuth, which Microsoft is moving to, and trying again when the mail server is away. Emails about loans, requests to borrow and invitations to a group (`addresses` and `mail.later` are ready for them).
- Inviting to groups and collections by username or link, with a yes from the person invited. Sharing now lists everyone on the server.
- Types visible only to their maker and the people who share a collection. They are now visible to the whole server.
- Listed public collections (now only by link), following, comments, and borrowing between people who share nothing.
- Limits per account on storage and lookups.
- A table of facets (`docs/architecture.md`, "Which database"), once people with tens of thousands of things are common. Filters and statistics now read every thing someone can see, which is fine for thousands.
- Commercial agreements with TMDB, BoardGameGeek and IGDB, and with PriceCharting, BrickEconomy and Numista to show their prices at all.
- Search across everyone's public collections. `pg_trgm` makes that quicker on PostgreSQL (`docs/architecture.md`, "Which database").

## A mobile app

Once HoardStuff is solid, and probably in a repository of its own: an app that keeps a copy on the phone, lets people add and change things without a connection to the server, and syncs them later. It could look things up at the sources by itself when there is internet but no way home. It needs an API here first, with a way to sign in an app and to settle two changes to one thing. Until then the installed site has an offline copy that is only for looking (`docs/architecture.md`, "On a phone").

## Set aside

- Mixed collections with several types: every page would need to handle several sets of fields. Make one collection per type instead.
