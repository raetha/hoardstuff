# Backlog

Known work for later, most useful first within each group.

## Next for home use

- Check TMDB, BoardGameGeek, IGDB, Metron and Google Books against their live services. `scripts/check_sources.py` asks them once it has their keys; the others are checked weekly.
- Read Amazon's own data download for Kindle and ComiXology, once there is a real one to look at (`docs/integrations.md`, "ComiXology and Kindle").
- Lending: a setting for a collection whose things nobody should ask for, and asking for a thing that someone only sees in a shared list.
- A production client ID from Trakt, before the first release: the one in `trakt.py` works for at most 16 people. The privacy policy it needs is on the website.
- More services to sync with. They are [services](https://github.com/raetha/hoardstuff-marketplace/blob/dev/docs/services.md) in the marketplace. Which ones to add, what each allows and the order to build in is in `docs/integrations.md`.
- Undo more kinds of changes: removed receipts and files, deleted places, copies counted together, spines, tags, loans and wishes (`docs/architecture.md`, "Undoing").
- Fix a rare clash on PostgreSQL: when someone deletes a place just while another puts a thing in a box that stands there, the box goes to the place around it, as it should, and the thing in it ends up without a place. `places.take_away` changes what it finds there before the other is done. Saving either puts it right.
- Let members of a shared collection say where a thing is now, even when it isn't theirs.
- Lookups for sports cards, coins and stamps, once a source allows it. Ask Numista whether an app that people share collections in may keep its details, and Colnect for an application key (`docs/integrations.md`).
- Recognize cards without a connection to the server, and those that lie on their side or upside down.
- More card games, each with a package and a service ([how](https://github.com/raetha/hoardstuff-marketplace/blob/dev/docs/card-games.md)). Which databases there are, and what is known of their terms, is in `docs/integrations.md`, "Card games to add".
  - First **Disney Lorcana** and **One Piece**: both have a free database without a key.
  - Then the others that sell most: **Riftbound**, **Gundam**, **Union Arena** and **Dragon Ball Super: Fusion World**.
  - Then **Star Wars: Unlimited**, **Flesh and Blood** and **Digimon**.
  - Once, for all games whose cards have one joined code, such as `OP01-001`: have the scanner read that (`small-print.js` in the plugin Card scanning). One Piece, Gundam, Union Arena, Dragon Ball, Digimon and Flesh and Blood need it.
- Keep a card collection in step with Moxfield or Archidekt.
- Stronger decks, in steps, each useful by itself (`docs/architecture.md`, "Decks"). Whatever it says is a hint: a deck that breaks a rule is never refused, and a custom one isn't checked.
  - What doesn't fit a type yet: too few or too many cards, more copies of one name than allowed (four, or one in Commander), a commander that is missing or of other colors, too large a sideboard. The numbers go beside each type in the package of its game. Some cards say themselves that a deck can have any number of them, such as Relentless Rats, so those need a list.
  - Banned and restricted cards. Scryfall, TCGdex and YGOPRODeck seem to say this for each card, but neither how nor on what terms has been checked. It changes several times a year, so it has to be asked again with the prices, not once.
  - A full check against the rules of a game would need rules of our own for each type, kept up to date by hand.
  - Cards for a deck that you don't have yet, to go on a wish list, and bringing in a deck list as text.
  - Undoing what was done to a deck, as with other changes.
- Try Rebrickable and Brickset with a real account, and ask Brickset for more than 100 questions a day before many people sync with it.
- Let's Encrypt without an open port 80, by adding a record at the domain's DNS provider (DNS-01). Each provider needs its own code, so perhaps as plugins.
- https for a home without a domain name: a certificate HoardStuff makes itself, which each device has to accept once.
- Lock the backups on the server too, for a backup folder at someone else's. Each night would need the password, and unchanged pictures could no longer be shared (`docs/architecture.md`, "Backups").
- Offer to put a backup back in the first steps of a new server. It now takes an account first, which the backup then replaces.
- Prices from Amazon on wish lists. Its Creators API needs the key of an Associates account with recent sales, so it could only be a key that a server's owner fills in.
- Plugins that add to all of HoardStuff (`docs/architecture.md`, "Towards plugins for the whole platform"), one step at a time, each with a plugin of ours that uses it. Loans, wish lists and lists stay built in, and show what each step has to be able to do:
  1. A part on the page of a thing, and one on the home page. Both only show something, so they can come first.
  2. Jobs, with the limits that services have now.
  3. Pages that belong to no collection, with what a plugin keeps for a person. After those, an entry in the menu, which needs room on a phone.
  4. Marks on things with a filter, and something to do with many things at once.
  5. Sharing what a plugin keeps, public links, and kinds of email.
- The marketplace for other people's packages (`docs/architecture.md`, "The marketplace"), once there are some:
  - Offer a type or theme that someone made in the app to everyone, as an issue or pull request at GitHub that the app fills in.
  - Point to packages in other people's own repositories, with a clear word that nobody here looked at them. Each version would need the same check first.
  - Services that are only a description, for sites that answer plain questions in JSON, so that a simple one needs no code.
- Birthdays and a timeline, as the owner thought of them (2026-12-31). Neither is needed for anything else:
  - A birthday that anyone can fill in and nobody has to, for children who don't sign in too. Only the family sees it, and never another group, a public page or an export that others make. It changes the privacy page (`docs/guide/privacy.md`).
  - With it, a thing with a day it was acquired says "You were 9 when you got this" to whom it belongs, and the child's name to the family.
  - Later, a timeline of what came when, for a person or a collection.
- Lists that fill themselves from a search.
- What a collection was worth over time. Only the last value and market price are kept.
- Market prices for books, comics, music, films, board games, sports cards and stamps. None of the services looked at has them on terms that fit (`docs/integrations.md`, "What things are worth").
- Series of board games from BoardGameGeek's families, once there is a token.
- More coin books, such as for Canada and the United Kingdom. Each needs its years and mints checked against published tables (`docs/coin-books.md` in the marketplace's repository).
- Anime from Simkl, which splits a series into titles of its own (`docs/integrations.md`).
- Straighten photos of covers and box fronts too, as is done for spines (`inventory/edges.py`), and find a spine in a full row more often.
- More with pictures, in the next three points: all optional, and none of it urgent. The owner's rule: the analysis stays on the server or the phone, and nobody has to upload a photo to another service. So finding what a thing is from a photo waits for fingerprints or a library that someone already made, instead of making them here for everything there is.
- Using a graphics card for keywords from pictures, in a separate, larger image.
- More with the numbers that each picture has already (`docs/architecture.md`, "Keywords from pictures"): "looks like this one" on a thing's page, finding a thing by taking a photo of it, and telling that the same picture was added twice.
- Read the text on a cover, spine or label with a small model for just that, to fill in a title or number.
- Cut the background away around a photo of jewelry or a figure.
- Optional help from a language model, such as describing a picture or filling in a whole form from it, with a key or a server of one's own. Never needed for anything: it is heavy to run at home, or paid.
- Translate it. All text is marked; how to add a language is in `docs/development.md`, "Translations". A language written from right to left also needs the stylesheet looked over.

## For a public site

- A turn for each address when many whole requests wait at once. They are now answered in the order they came (`hoardstuff/worker.py`).
- Single sign-on: end sessions here when the service says someone signed out or was blocked (back-channel logout), let a group there decide who runs the server, hide the password form, and more than one service of your own.
- Authenticator keys encrypted with a key kept apart from the database.
- Email: connecting a Microsoft account, as with Google's, since Microsoft is moving away from passwords, and trying again when the mail server is away. Emails when someone shares a collection or a list with you, and a link in each email that turns its kind off without signing in (`hoardstuff/notices`).
- Inviting to groups and collections by username or link, with a yes from the person invited. Sharing now lists everyone on the server.
- Types visible only to their maker and the people who share a collection. They are now visible to the whole server.
- Listed public collections (now only by link), following, comments, and borrowing between people who share nothing.
- Limits per account on pictures and lookups. Files have one.
- Files and pictures in object storage such as S3 (`docs/architecture.md`, "Files").
- A table of facets (`docs/architecture.md`, "Which database"), once people with tens of thousands of things are common. Filters and statistics now read every thing someone can see, which is fine for thousands.
- Commercial agreements with TMDB, BoardGameGeek and IGDB, with Discogs before a paid service syncs with it, and with PriceCharting, BrickEconomy and Numista to show their prices at all, and a higher limit from Brickset. Scryfall forbids asking money for its data, so cards have to stay in what is free. Metron allows commercial use of its facts, but covers of comics need a decision (`docs/integrations.md`, "Metron").
- Search across everyone's public collections. `pg_trgm` makes that quicker on PostgreSQL (`docs/architecture.md`, "Which database").

## Home Assistant

An integration for [Home Assistant](https://www.home-assistant.io), in a repository of its own, that reads from the API (`docs/guide/api.md`). Comparable ones, such as Mealie's and those people made for Homebox, ask for an address and a token and show numbers, so start there:

- Sensors for how many things and copies there are, for everything and for each collection, and what they are worth. `/summary` gives all of it at once.
- How many things are lent out and how many are late, so that an automation can remind someone.
- The `server` number tells two servers apart, and recognizes one that moved to another address. When the token stops working, Home Assistant should ask for a new one.
- Later: signing in instead of copying a token, wish lists as to-do lists, and an action to find where something is.
- People first add it through HACS. To come with Home Assistant itself, its code that talks to HoardStuff has to be a package of its own on PyPI.

## A mobile app

Once HoardStuff is solid, and probably in a repository of its own: an app that keeps a copy on the phone, lets people add and change things without a connection to the server, and syncs them later. It could also read and write [NFC tags](guide/tags.md) on an iPhone, where a page can't. It could look things up at the sources by itself when there is internet but no way home. The [API](guide/api.md) is there for it: it says what changed since the last time. Still to come are changing things, settling two changes to one thing, and a way to sign in an app without copying a token (`docs/architecture.md`, "The API"). Until then the installed site has an offline copy that is only for looking (`docs/architecture.md`, "On a phone").

## Set aside

- Mixed collections with several types: every page would need to handle several sets of fields. Make one collection per type instead.
