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
- A **personal type** holds what one person changed about a type for themselves: whether they collect it, and fields they added. A type is on when a family they are in collects it (`Group.types`), when the person made it, or when they can see a collection of it; their own choice comes first. Turning one off only hides it (`inventory/collecting.py`), so a link to a hidden collection still works.
- **Added fields** belong to the collection's owner and show for everyone it is shared with. Their keys start with `my-`, which a type's own keys never do, so a lookup can't fill them and an update to a built-in type can't clash with them.
- A **collection** has one type, one owner and a wall colour. A **membership** shares it with one person or one group. See "Who can do what".
- An **item** has the columns everything shares (title, maker, year, identifier, place, condition, price) and `data` for its collection's fields. It can also name an `owner`, who a loan request will go to. `belongs_to` works out whose it is: with no owner, a `joint` collection's thing is everyone's, and any other's is the collection's owner's. Someone who loses access keeps their name on their things. `search_text` and `sort_title` are worked out on save, so searching and sorting behave the same on every database.

## Who can do what

One set of rules covers one person, a family, friends and the public. A collection starts private, and is opened up in one of three ways.

| Shared with | Meant for | What is different |
| --- | --- | --- |
| Nobody | One person | Nothing about owners or groups shows |
| A **family** group | A household | A new collection for it is `joint`: things are everyone's unless marked. Its managers can change everything the family adds to, and pick what it collects |
| A **friends** group, or single people | A club, a shared game library | Each person's things stay theirs. Managing the group only means deciding who is in it |
| A **public link** | Anyone | Looking only, without an account |

| In a collection, a | Looks | Adds | Changes | Moves things out |
| --- | --- | --- | --- | --- |
| Viewer | yes | | what they own | what they own |
| Member | yes | yes | what they own, and everyone's things they added | the same |
| Manager | yes | yes | everything | what they own, and everyone's things |
| Owner of the collection | yes | yes | everything; also its settings, sharing and deletion | what they own, and everyone's things |

- The most that any share gives someone counts. A family's managers are lifted from member to manager, never from viewer, so showing a family your books doesn't let anyone change them.
- Only its owner can move a thing that has one, because moving can take it out of everyone else's sight. It goes to a collection of the same type that they add to, and stays theirs.
- Running the server opens nobody's collections or groups.
- A public page is made from the same templates with `Collection.public` set. It leaves out places, prices, notes, barcodes, owners and added fields, and searches only titles and makers, so a search can't uncover the rest. The address holds a random token, and `public_links` in Settings stops all of them.

## Signing in

- Two-step sign-in is each person's choice, and is on as soon as they have an authenticator app or a passkey (`accounts/two_step.py`). A right password then only starts a ten-minute wait for the second step. The same goes for a password link, so whoever makes one can't use it to skip the second step unnoticed: turning two-step off is a separate action on the People page.
- A passkey is both steps at once, since the server insists that the device checked the person. It belongs to the host name it was made at.
- Five wrong codes stop further tries for a quarter of an hour, counted per person and not per address. An authenticator code works once.
- Changing how you sign in needs a sign-in, password or passkey from the last quarter of an hour, because sessions last for weeks.
- Recovery codes are kept as hashes. Authenticator keys are stored as they are: a code can't be checked against a hash, and encrypting them with the secret key would lock everyone out if that key were lost, while it usually sits beside the database anyway.

## HTTPS and proxies

`hoardstuff/https` serves https without a second program in the image, and works out who a request is from.

- Gunicorn serves either http or https. `worker.py` adds https on port 8443 beside http on 8000, which a proxy, the health check and Let's Encrypt need. It reads the certificate again when the file changes, so a new one needs no restart.
- The certificate and key are one file in `/data/tls`, only readable by the app's user, and replaced in one go. They aren't in the database, since a server that shares one has a proxy in front.
- Let's Encrypt checks the name over http (HTTP-01), which works with any domain but needs port 80 open. A thread in each worker looks once a minute, and a lock lets one of them do the work. It renews when Let's Encrypt suggests, or after two thirds of the certificate's life, because those lives are getting shorter.
- `FrontDoorMiddleware` runs first and puts the real address in `REMOTE_ADDR`, so nothing else has to know about proxies. It reads `X-Forwarded-For` from the end, for as long as trusted proxies wrote it, and takes the headers away. No proxy is trusted by default, not even private addresses: Docker can make everyone seem to come from one.
- `X-Forwarded-Proto` is also believed for the https address in Settings. Making that up only gets someone cookies that their own browser won't return.
- Over https the session and form cookies have names starting `__Host-`, which browsers accept only over https. So http and https at one name don't get in each other's way, and nobody can plant a session over http.
- There is no strict transport security header (HSTS): it would lock a household out for as long as a certificate is broken.

## Lookups

`lookup.find(kind, query)` tells barcodes and ISBNs from titles by their check digit, then asks the sources for that kind in order and stops at the first with an answer. Films and board games have no barcode database of their own, so UPCitemdb names the product and that name is searched for.

- Answers are kept for a day, and each source's pace limit is respected.
- Results are signed before they go to the browser, so what comes back to be saved is something the server really found.
- Covers are only fetched from public https addresses, checked again at each redirect, and re-encoded before they are stored.
- To add a source: a class in `lookup/sources.py` that returns `Candidate`s, and its place in `lookup/__init__.py`.

## Other services

Every service to import from or sync with is a plugin (`hoardstuff/plugins`): a class that says what it can do, which is reading a file, or fetching from and writing to someone's account. Ours and other people's are the same kind of class. [plugins.md](plugins.md) is the guide, and [integrations.md](integrations.md) lists what each service allows.

- Plugins only turn what a service has into records and back. They never touch the database, so who may see and change what is decided in one place, and a file can be shown before anything is saved.
- A record keeps facts about the thing apart from what one person made of it: reading status, dates, progress, rating and review.
- Someone else's plugin is code that runs inside HoardStuff and can do all it can. So only whoever runs the server can add one, as a file in a folder that they mount. There is no button for it, and it isn't in the data folder, where a fault that lets someone write a file would then also let them run it.
- A plugin that doesn't load is left out, and the rest still work.

## Look

Controls are plain and the same everywhere: ink, white, and lime for the one main action. Collections bring the colour. Spine width comes from page count, height from format, and colour from the cover, or from the title when there is none. A thing without a picture gets a drawn cover, so a shelf never looks unfinished. Digital copies are a dashed outline: there, but not there.

## Towards hoardstuff.com

Already in place: every page checks access per collection, sign-up is a setting, storage goes through Django's interface (so covers can move to object storage), and several workers can share Redis. Still needed, in `docs/backlog.md`: email, finding people without listing everyone, types that aren't visible to the whole server, limits per account, background lookups, and commercial terms with TMDB and BoardGameGeek, whose free access is for non-commercial use.
