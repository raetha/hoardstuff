# Notes for Claude sessions

HoardStuff is a self-hosted web app for a household's collections: Django with server-rendered pages, one container, SQLite by default. The guide is `docs/development.md`, the design and its reasons are in `docs/architecture.md`, later work is in `docs/backlog.md`, and what other trackers allow is in `docs/integrations.md`.

## How we work

- **Branches** (`docs/development.md`, "Branches and releases"): never push to `main`; it gets one squash-merged pull request per release, which the owner merges. Claude runs `dev`: small, settled changes go straight to it, anything else through a `try/<topic>` branch and pull request that Claude squash-merges once CI is green. `dev` must stay releasable.
- After every push to `dev`, check that its CI run went green: `gh api "repos/raetha/hoardstuff/actions/runs?branch=dev&per_page=3"`.
- Record each change users would notice under `## [Unreleased]` in `CHANGELOG.md`, written for people who run HoardStuff. Released sections are frozen.
- A change to what people see or set also updates its page in `docs/guide/`, in the same pull request. That folder is the website's guide, and the demo there is built from the app (`docs/development.md`, "The website").
- A change to what is stored, or to what goes to another service, also updates `docs/guide/privacy.md` and its date. Trakt's production access depends on that page and on the notice in the footer.
- `VERSION` in `hoardstuff/__init__.py` holds the expected next version. Never date the changelog, remove `DRAFT` or open the release pull request unless asked.
- **Migrations are only added.** The owner's server follows `dev`, so its database has to survive every build: never edit, rename or delete a migration that is on `dev`, also not for a changed choice or label. Add one, name it in that app's `migrations/latest.txt`, and fill what a new column needs for the things that are there already. If `latest.txt` conflicts with `dev`, someone else added one first: delete yours, merge `dev`, and make yours again on top (`docs/development.md`, "Migrations"). A release puts one for each app in their place, with only what differs from the release before (`scripts/release_migrations.py`), on its own branch and not before.
- HoardStuff is for small private groups who know each other: families, friends, teams, clubs. Large and public servers aren't supported (`docs/guide/README.md`, "Who HoardStuff is for").
- The licence is FSL-1.1-ALv2, chosen by the owner. Call HoardStuff "source available", never "open source". A new library must allow use in a paid service: no GPL or AGPL.

## Validate

- `bash scripts/run_tests.sh`: ruff, the changelog check and pytest. Tests never use the network.
- `python scripts/test_upgrade.py origin/dev`: a database from `dev` still works after your migration.
- `python scripts/test_together.py`: several people change the same things at once, and nothing is lost. After a change to how something is saved, on PostgreSQL and MariaDB too. CI does.
- `python scripts/test_release.py`: a release made now would work, for new databases and those of the last one. CI does both.
- `docker build -f docker/Dockerfile -t hoardstuff:test .`, then `scripts/test_image.sh hoardstuff:test sqlite` (or `postgres`, `mariadb`).
- Look at interface changes in a browser, narrow and wide, light and dark. `scripts/check_pages.js` goes through every page of the demo and finds script errors, what doesn't fit and what axe-core sees, which the tests can't.

## Code

- Every view that takes a collection or item gets it through `open_collection` or `open_item` in `inventory/access.py`, which check access. What someone can't see answers 404. Changing an item goes through `open_to_change`, and moving it asks `can_move`: the rules are in `docs/architecture.md`, "Who can do what".
- Several things at once get their collections with `access.shelve(items, access.shelves_of(person))`, never one by one: that is a query for each. A job uses `access.for_a_job`.
- What several pages do goes in a module of its own, not in a page's `views.py` for others to import: see "Where things are in the code" in `docs/architecture.md`.
- Read an answer from another service only with `body_of` or `read` in `lookup/http.py`, which notice one that breaks off or never ends.
- What a plugin gives is used only after `lookup/doubt.py` has gone over it: a new way to ask one, or a new field of `Candidate`, `Member` or `Record`, is added there. Read JSON from outside with `doubt.loads`, and follow a redirect only through `http.getting` (`docs/architecture.md`, "What comes from elsewhere").
- The number of a row that a request names is read with `asked.number` or `asked.numbers`, never `int`: SQLite gives an error for a long one.
- Open a zip file that someone sent only with `open_zip` in `plugins/files.py`, and cut a text to a few hundred letters before looking for a pattern with two repeats next to each other in it (`docs/architecture.md`, "What one person can use up").
- Anything new on a collection or item page must stay off its public page (`shelf.public`), unless anyone at all may see it.
- Where a thing is reaches a page, a search or a file only through `places.Places(person)`, which knows what that person may see (`docs/architecture.md`, "Where things are"). Never read `item.place` to show it: pages use `item.where`.
- A place's label (`inventory/labels.py`) shows its name and code, never its note or what is in it. A scanned one is only searched for its code: never follow the address on it.
- What a scanned code is on comes only from `tags.holders`, and a code is put on something only with `tags.put_on` (`docs/architecture.md`, "Tags"). Show codes only to whom `private.knows` says.
- The copies of one card are items with one `card_key` (`copies.one_card`), and a collection shows them as one tile through `copies.piles`. A photo of someone's own copy is a `Picture` without a `source_url`: read them with `copies.own_photos`, and never count another copy with one that has any (`docs/architecture.md`, "The copies of a card").
- How many copies of a card are where comes only from `inventory/whereabouts.py`, decks among them, and has to add up to all of them.
- The things of a list come only through `lists.showing.Showing`, which knows what each viewer may see of them, by the rights of whoever added each (`docs/architecture.md`, "Lists"). Put things in with `lists.keeping.put`, with `by` for anyone but the list's owner.
- Who has a lent thing reaches a page, a search or a file only through `lending/loans.py`: call `loans.tell(person, *items)` and read `item.lent` (`docs/architecture.md`, "Lending").
- What is in a box set is an item with a `box`, and follows it (`Item.FOLLOWS`). A bulk `.update()` of those columns must include it, and a page that shows a shelf asks for `box=None` (`docs/architecture.md`, "Box sets and seasons").
- What plugins keep, such as decks and coin books, is in the tables `Bundle` and `Inside`, written only by `bundles/keeping.py`. How many of a thing are in which comes only from there too: a row of `Inside` can say more than there are (`docs/architecture.md`, "What plugins keep"). The names of a plugin and its kinds are stored: never rename one. Our own pages show what holds things with the plugin's `Words`, and never name a deck. What a card game has goes in its package, never written out elsewhere, and a key of a deck type is never renamed (`docs/architecture.md`, "Decks").
- A plugin with a feature, such as Decks, is in raetha/hoardstuff-marketplace, `features/`, and gets everything through `plugins/features.py` and the stand-ins in `plugins/here.py`. What is new there asks what the person may see, never gives out a model, and needs a permission in `packages/plugin_checking.py` if it tells more than before. Our own pages call a plugin only through `plugins/running.py`, which survives a fault (`docs/architecture.md`, "Plugins with features").
- What goes with what (a game's expansions) is written only by `inventory/additions.py`: `join`, `part` and `settle`. Where a person says so, put `additions.by_hand(item)` around it, inside `history.doing`. A page that shows a shelf goes through `additions.standing`, and names a base only as `additions.bases_of` allows (`docs/architecture.md`, "What goes with something else").
- Show `item.called`, not `item.title`, where someone picks between things: it says which season.
- Changing many things goes through `inventory/several.py`, which asks for each one what the person may do. A new kind of detail or a new rule about who may change something belongs there too (`docs/architecture.md`, "Several things at once").
- What differs between card games is only in the package of each (`magic`, `pokemon`, `yu-gi-oh`), which `card_games/` makes a `CardGame` of, and a lookup plugin belongs to one through `only`. Never ask which game a card is from elsewhere: add a part to `CardGame`, and to its check in `packages/for_plugins.py`. Finishes and the keys of deck types are stored, so never rename them (`docs/card-games.md` in the marketplace).
- Others change the same things meanwhile (`docs/architecture.md`, "Several people at once"). A new model is a `together.Model`, whose `save()` writes only what was changed: after a query's `update()`, use `thing.write`. Give `history.doing` every thing that decides, and change a thing or fill in its form only inside it. What several rows have to agree on is asked after holding the row above them (`together.held`, `places.hold`).
- A form about something that several people can change has `AsOpened` before its class and `{{ form.opened }}` on its page. Raise `together.Clash` where someone else was quicker, never an error.
- What someone marks as a gift on a wish list (`Gift`) is read only in `_marks` and `_give` in `wishes/views.py`. The list's owner must never see it, or be told that there is any. A wish is not an `Item`.
- Price, value, store, date bought, notes and `private` fields go through `inventory/private.py`: call `private.withhold(person, *items)` before showing things from a shared collection, and use `private.known_to` in queries.
- The offline copy (`phone/views.py`) stays on people's devices, so it only has what everyone who can open a collection sees. Never add places, prices, notes, loans or private fields to it. Only `offline_copy` may answer 401: a browser then deletes its copy.
- A file that `offline.html` loads goes in `FILES` there.
- Keywords from pictures (`hoardstuff/seeing/`) stay in their own table: nothing there may write a detail, a tag or a list, or bring back what is in `Keywords.dropped`. The model and the words are the plugin `picture-keywords` in raetha/hoardstuff-marketplace, whose `docs/picture-keywords.md` has the rules for them: never rename a word. Reach it only through `seeing/__init__.py` or `running.sight()`, which is nothing where it isn't installed (`docs/architecture.md`, "Keywords from pictures").
- What a download takes (size, free space, disk, memory) comes only from `hoardstuff/needs.py`, is shown before it is turned on, and is checked with `fits()` before it starts. Never write such a number in a page or template.
- What a thing is worth is `item.worth`, after `values.tell(person, *items)`. Never read `item.market_price`: some services let only the key's holder see it (`docs/architecture.md`, "What things are worth"). Show the day beside it: `item.market.found_at`, or `item.worth_on`.
- What HoardStuff does for a type is a feature named in `inventory/features.py` and given by its package, asked for as `type.has.one_card`. Never ask which type something is elsewhere: no `lookup == "cards"`, no slug, no shape (`tests/test_features.py` looks for it).
- A thing without a spine (`type.has.flat`: cards, coins, stamps, art) shows `_front.html` where others show `_spine.html`. What a view is called comes from `looks.views_of`.
- What a collection is divided into comes only from `inventory/sections.py`, and everyone sees it: a private field never may be one.
- Marks of consoles are our own drawings in `inventory/machines.py`, never a maker's logo (`docs/integrations.md`, "Consoles and computers"). A new platform needs one.
- The picture of a thing's spine is written only by `inventory/spines.py`, never by saving the item. A new version is a new file. `spines.straighten` and the preview in `app.js` do the same steps: change both together (`docs/architecture.md`, "Photos of spines").
- Which pictures keywords come from is said only by `keeping.telling`: a photo of art with its frame (`Picture.cut`) has no say beside the image alone. A change to several pictures at once is read with `history.names` (`docs/architecture.md`, "Photos of art").
- A thing's files (receipts, rules) are shown only as `files/keeping.seen_by` allows, and never on a public page or in a list. Content goes through `default_storage` (`docs/architecture.md`, "Files").
- `Item.objects`, `collection.items` and `Collection.objects` leave out what is in the bin, sold, given away or lost. Use `everything` (`collection.items(manager="everything")`) where every row counts, such as deleting. A filter through another table (`item__…`) needs the conditions in `HERE` added. Only `inventory/removing.py` writes those columns (`docs/architecture.md`, "What was removed").
- The first page is made of parts, which each person arranges (`User.home`, `inventory/home_views.py`). A new one goes in `SECTIONS` and `_parts` there, and only shows when it has something.
- A field with `column` shows in the List view, which reads fields only through `inventory/columns.py`.
- Sign people in through `two_step.start` or `two_step.finish`, never `login` alone, unless the account was just made. Views that change how someone signs in use `@confirm_first`.
- `User.email` is confirmed, and written only by `addresses.confirm`. Every account has that or a typed one in `new_email`: show and use only the first. Email goes through `mail.send` or `mail.later`, and links in it come from `mail.link`, never from the request (`docs/architecture.md`, "Email"). A change to how someone signs in calls `addresses.tell`.
- Emails about what others do go through `notices/telling.py`, which knows who wants which. Call it after the change is saved, outside the transaction. A new kind goes in `Kind`.
- Someone from another service gets an account only through its `Identity` (`hoardstuff/sso/`), never by name or email address. They may have no usable password: before removing a way in, ask `sso.ways_left`.
- Nothing in the main loop of `hoardstuff/worker.py` may wait: a thread does that, inside `away`. After a change there, or a new gunicorn, run `scripts/test_floods.py` (`docs/architecture.md`, "What one person can use up").
- `REMOTE_ADDR` and `request.is_secure()` are already right behind a proxy (`https/middleware.py`). Never read `X-Forwarded-*` headers yourself.
- A new address with a token in it goes in `loggable` there, so that the token stays out of the log.
- A session without a `Device` row is signed out by `DeviceMiddleware`. `login` makes the row, so tests use `client.force_login`, never a session made by hand.
- A new table with something about a person needs `on_delete=CASCADE` to them, and a new kind of file has to be removed in `accounts/leaving.py` (`docs/architecture.md`, "When someone leaves").
- Backups hold everything in `/data`, and link files in `MEDIA_ROOT` instead of copying them. So a file there is written once and never changed: a new version gets a new name (`docs/architecture.md`, "Backups").
- Putting a backup back can be cut off at any moment and has to go on or go back: a new step in `backups/restoring.py` must be fine to do twice (`docs/architecture.md`, "Putting one back"). A new file at the top of `/data` that belongs to this machine goes in `making.LEFT_OUT`, and so does every key.
- A SQLite file that someone else may have made is opened only after `backups/doubting.look`, and only its rows are ever used. A new file in a backup is sealed by itself (`backups/sealing.py`), but its name at the top of `/data` has to fit `making.PLAIN_NAME`, or it isn't put back.
- What people can put in has to come back from an export: `exporting/gather.py` writes it, `importing/restoring.py` reads it, and `tests/test_restoring.py` fails for a new table or column that neither knows (`docs/architecture.md`, "Bringing it back").
- The database is checked and repaired when HoardStuff starts, by `siteconfig/structure.py`. A repair only adds: it never drops or overwrites anything, and tells what it can't put right (`docs/architecture.md`, "Keeping the database right").
- The built-in types, and the themes Harbour and Library, are packages in raetha/hoardstuff-marketplace, and `packages/included/` is a copy: change them there, raise their version, and run `scripts/get_packages.py` (`docs/architecture.md`, "Types, themes and plugins as packages"). What a package can say is checked in `packages/checking.py`: a new feature or property is added there too.
- Which packages there are comes only from `packages` (`EVERY`, `THEMES`, `SERVICES` and so on), read once at the start. Any service, feature or theme can be turned off: a page never relies on one, and asks `loaded().plugins.get(…)`. Code from `/data` runs only after `signing.check_package`, or from the folder `unsigned` where the container's configuration allows it. A new way in goes through `arriving.take` (`docs/architecture.md`, "The marketplace").
- A type's field `key` names stored values: never rename one in a package.
- Fields people add to a type (`PersonalType.fields`, keys starting `my-`) are never filled by a lookup. Pages use `collection.fields`; anything that needs every detail uses `details.fields_of`.
- Never write a described detail (title, series, `data`, cover) and only `save()`: go through `details.changing`, `details.save` or `details.take`, or a refresh will overwrite what someone changed. "Whose word a detail is" in `docs/architecture.md` has the rules.
- A page or job that changes things for someone does it inside `history.doing(person, kind, *items)` and says so with `history.tell`, which adds Undo (`docs/architecture.md`, "Undoing"). Ask other services before it, since it is one transaction. A new column about a copy goes in `COPY` in `inventory/history.py`.
- A picture that was taken away stays 30 days for undoing: `Picture.objects` and `item.pictures` leave it out, `Picture.everything` has it.
- `@kept.until_changed` keeps a function's answers in memory until anything in the database changes (`docs/architecture.md`, "What is kept in memory"). Never change what comes out of one, and never let one depend on a table in `kept.QUIET`, the time or the language.
- Search and statistics read `things.seen_by(person)`. Its things only have some columns and are shared: fetch an `Item` to show or change one.
- A link that leaves HoardStuff has `target="_blank" rel="noreferrer"`, or the tests fail. `app.css` gives it its arrow. Only signing in or linking somewhere that sends people back stays in the same tab.
- A link or form that only downloads has `data-stays`, or the line that says a page is on its way stays.
- A way to filter or count things is a facet in `inventory/facets.py`, which search and statistics share. Statistics never count what a friend paid.
- How far someone is with many things comes only from `tracking/progress.py`, as `item.far` and `item.rated`. A `Personal` is only ever read for the person who asks.
- Coin books are the plugin `coin-books` in raetha/hoardstuff-marketplace, whose `docs/coin-books.md` has the rules for them. Never rename a key in its `printed.py` or change a line's place that is there: books and left out places are stored by them. Never add a catalogue's numbers.
- LEGO, cards and comics never say what is missing while someone browses (`series.is_quiet`), only on the pages they open for it. A list that goes by maker instead of series has `by="maker"`.
- What someone lacks comes only from `series.lay_out` (`docs/architecture.md`, "What is missing from a series").
- The services (TMDB, Trakt and so on) are packages in raetha/hoardstuff-marketplace, `services/`, with their guide in its `docs/services.md`. Each names the websites it asks and is kept to them by `lookup/limits.py`: a new way to send a request, or an address that a service gives us to ask, calls `limits.check` (`docs/architecture.md`, "Other services").
- A service gets someone's password only in a plugin's `log_in`, once, in the body of a request. Never keep or log it. A token that a service wants in its address goes in `ask(hide=…)`.
- A source that wants a key has its steps in `docs/guide/keys.md`, under a heading that its `lookup_key` links to. They are for people who have never seen an API.
- What a sync or import plugin reads, sends or can't do is also in `docs/guide/comparing.md`, beside the others for that type: a change to one, or a new one, updates its column there.
- Every package but a theme can have an `icon.svg` in its folder. Show it with `{% service_mark plugin %}`, `{% type_mark kind %}` or `{% package_mark entry %}`, never by serving the file, and never recolour or fade a service's. Which logos may be shown is in `docs/integrations.md`, "Icons". A theme is shown by its colours (`_theme_strip.html`, `_theme_sample.html`).
- Discogs' pictures, prices and collection data may not be used commercially, so never keep its pictures (`docs/integrations.md`, "Discogs").
- Recognizing cards is the plugin `card-scanning` in raetha/hoardstuff-marketplace, whose `docs/card-scanning.md` has the rules for it: the fingerprint is made in its `files/cards.js` and `prints.py`, bit for bit the same. What any plugin of the camera needs is here: `static/scan.js`, `inventory/by_camera.py`, `lookup/by_picture.py`, `plugins/recognizing.py` and `plugins/fetched.py`, and `CollectionType.camera` says whether a type has one (`docs/architecture.md`, "Cards by their picture"). Never send the camera's picture to the server, except the cut out card that someone ticked to keep (`photo_views.scanned`).
- Read a service's key with `connections.login`, or `lookup_login` in a plugin, never from siteconfig. Lookup keys are the server's. Only a service that wants everyone to use their own gets `personal=True`.
- Text on screen is marked for translation, never with an f-string (`docs/development.md`, "Translations"). A test finds what isn't.
- A built-in type's names, labels, choices and units are stored and compared in English. Show them with `said` or `counted` (`inventory/wording.py`), and never save or compare what those give.
- What `addresses.tell` or an email gets is from `gettext_lazy`: it is written in the language of who gets it.
- Text on screen is short, plain, and says what happens. Pages must work without JavaScript, apart from adding rows to a type.
- A day with a time is shown with the filter `moment` (`clock.py`), which knows each person's time zone and 12 or 24 hour clock. In an email it gets the person: `clock.moment(when, person)`.
- Which database is used comes from `env.database_address`, never from `HOARDSTUFF_DATABASE_URL` alone (`docs/architecture.md`, "Setting up").
- Text sizes in `app.css` are in `rem` and the widths in `@media` in `em`, so that they follow the text size set in the browser. Only letters on a drawn cover or spine are in pixels.
- Colours come from the theme's variables in `app.css`, never written out: a server can replace them all. A new variable goes in both themes there, in `COLORS` in `packages/checking.py`, in every theme package and in `siteconfig/branding.py`. Words on a colour that isn't a theme's get theirs from `colors.text_on`.
- A short task that starts from a list or a thing opens over it: put `data-popup` on its link (`static/popup.js`, `docs/architecture.md`, "Popups"). It must still work as a page. A redirect to a next step, not the end, goes through `popups.onward`, and a Cancel link has `data-cancel`.
- Password managers are kept off every page (`data-1p-ignore` on the body), except where someone signs in or changes how they do. Such a page has an empty `{% block fills %}`, and a field on it that isn't about signing in has `data-1p-ignore`.
- A form with `data-autosubmit` needs a button with `data-go`, for the keyboard.
- The page policy allows no inline scripts or `<style>`. `style` attributes are allowed, for the colours and sizes worked out per item.

## Hard-won facts

- On MariaDB, Django empties a nullable key before it deletes what it points to. Rows that a check constraint forbids to be without a holder (`Place`, `Connection`) have to be deleted before their person or family.
- Gunicorn's main process must never load the settings, or a database chosen in the setup steps is never used. So `hoardstuff/__init__.py` and `hoardstuff/worker.py` import nothing that needs them.
- PyMySQL stands in for mysqlclient (`settings.py`) and has to claim a version Django accepts. A Django update can raise the version it asks for.
- `LoginView` puts its own `site_name` in the template context, so ours is `server_name`.
- A Django template tag can't span lines: it is then shown as text, without an error.
- BoardGameGeek's XML API answers 401 without a registered application's token.
- The image has no shell, and only `/data` and `/tmp` can be written in it ("The image" in the guide). Nothing may call out to another program or write elsewhere.
- The Cover Art Archive redirects to plain-http addresses; `covers.download` asks for the https one.
