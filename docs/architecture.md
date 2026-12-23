# Architecture

What HoardStuff is built from, and why. Aim: easy to run at home today, without closing the way to a large public site (hoardstuff.com) later.

## Choices

| Choice | Why | What it costs |
| --- | --- | --- |
| **Django**, server-rendered pages | Accounts, permissions, migrations, and SQLite, PostgreSQL and MariaDB from one set of models, all long-lived and well known | Highly interactive screens need more hand-written JavaScript |
| **No front-end build** | One stylesheet and one small script. Nothing to compile, and pages stay fast on old phones | No component library |
| **SQLite by default** | A household needs nothing else. Write-ahead logging lets people read while someone saves | One server only, so a public site uses PostgreSQL |
| **Redis or Valkey optional** | One worker keeps lookup answers and request pacing in memory. Several workers need to share them | Without it, those are forgotten on restart |
| **PyMySQL** for MariaDB | Pure Python, so the image needs no compiler and arm64 builds are quick | Django only officially supports mysqlclient, so CI runs every test on MariaDB |
| **Type fields as JSON** on each item | Built-in and home-made types work the same, without a migration per type | The database can't check them; the form does |

## Data

- A **collection type** says what its things are called, their shape on the shelf, which sources to ask (none, for home-made types unless their maker says otherwise), and its own fields. The four built-in ones live in `inventory/builtin_types.py` and are copied into the database after each migration.
- A **personal type** holds what one person changed about a type for themselves: whether they collect it, and fields they added. A type is on when the family collects it (`family_on`), when the person made it, or when they can see a collection of it; their own choice comes first. Turning one off only hides it (`inventory/collecting.py`), so a link to a hidden collection still works.
- **Added fields** belong to the collection's owner and show for everyone it is shared with. Their keys start with `my-`, which a type's own keys never do, so a lookup can't fill them and an update to a built-in type can't clash with them.
- A **collection** has one type, one owner and a wall colour. A **membership** lets another person look or edit. Running the server doesn't open other people's collections.
- An **item** has the columns everything shares (title, maker, year, identifier, place, condition, price) and `data` for its collection's fields. In a shared collection it can also name an `owner`, one of the people sharing it; empty means it belongs to all of them. This is who a loan request will go to. Someone who stops sharing keeps their name on their things. `search_text` and `sort_title` are worked out on save, so searching and sorting behave the same on every database.

## Signing in

- Two-step sign-in is each person's choice, and is on as soon as they have an authenticator app or a passkey (`accounts/two_step.py`). A right password then only starts a ten-minute wait for the second step. The same goes for a password link, so whoever makes one can't use it to skip the second step unnoticed: turning two-step off is a separate action on the People page.
- A passkey is both steps at once, since the server insists that the device checked the person. It belongs to the host name it was made at.
- Five wrong codes stop further tries for a quarter of an hour, counted per person and not per address. An authenticator code works once.
- Changing how you sign in needs a sign-in, password or passkey from the last quarter of an hour, because sessions last for weeks.
- Recovery codes are kept as hashes. Authenticator keys are stored as they are: a code can't be checked against a hash, and encrypting them with the secret key would lock everyone out if that key were lost, while it usually sits beside the database anyway.

## Lookups

`lookup.find(kind, query)` tells barcodes and ISBNs from titles by their check digit, then asks the sources for that kind in order and stops at the first with an answer. Films and board games have no barcode database of their own, so UPCitemdb names the product and that name is searched for.

- Answers are kept for a day, and each source's pace limit is respected.
- Results are signed before they go to the browser, so what comes back to be saved is something the server really found.
- Covers are only fetched from public https addresses, checked again at each redirect, and re-encoded before they are stored.
- To add a source: a class in `lookup/sources.py` that returns `Candidate`s, and its place in `lookup/__init__.py`.

## Look

Controls are plain and the same everywhere: ink, white, and lime for the one main action. Collections bring the colour. Spine width comes from page count, height from format, and colour from the cover, or from the title when there is none. A thing without a picture gets a drawn cover, so a shelf never looks unfinished. Digital copies are a dashed outline: there, but not there.

## Towards hoardstuff.com

Already in place: every page checks access per collection, sign-up is a setting, storage goes through Django's interface (so covers can move to object storage), and several workers can share Redis. Still needed, in `docs/backlog.md`: email, finding people without listing everyone, types that aren't visible to the whole server, limits per account, background lookups, and commercial terms with TMDB and BoardGameGeek, whose free access is for non-commercial use.
