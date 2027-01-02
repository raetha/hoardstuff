# Development guide

## Layout

| Path | What it is |
| --- | --- |
| `hoardstuff/accounts/` | People, signing in, two-step sign-in, first-run setup |
| `hoardstuff/setup/` | The steps on a new server, and choosing its database |
| `hoardstuff/siteconfig/` | Settings saved from the web page or pinned by a variable |
| `hoardstuff/mail/` | Sending email, and its settings page |
| `hoardstuff/sso/` | Signing in with an account at another service, over OpenID Connect |
| `hoardstuff/https/` | Certificates, Let's Encrypt, the https port, and requests through a reverse proxy |
| `hoardstuff/groups/` | Families and groups of friends |
| `hoardstuff/inventory/` | Types, collections, items, covers, and how things look |
| `hoardstuff/packages/` | Types, themes and plugins as packages: reading, checking and signing them, and our own in `included/` |
| `hoardstuff/market/` | The marketplace: getting its list and packages, updates, and its pages |
| `hoardstuff/seeing/` | Keywords from pictures: getting the model, the job that looks, and what is kept. The model itself is a plugin |
| `hoardstuff/files/` | Receipts, rules and other files that people keep with a thing |
| `hoardstuff/lists/` | Favorites and lists |
| `hoardstuff/bundles/` | What plugins keep, such as decks and coin books: which things are in one, and how many |
| `hoardstuff/decks/` | The pages of decks |
| `hoardstuff/lending/` | Loans, and asking to borrow |
| `hoardstuff/notices/` | Emails about what others did, and who wants which |
| `hoardstuff/phone/` | Installing it on a phone, and the offline copy |
| `hoardstuff/api/` | HoardStuff for other programs, and the tokens that let them in |
| `hoardstuff/wishes/` | Wish lists, gifts, links to shops and their prices |
| `hoardstuff/lookup/` | Finding a thing's details: what to ask which source, and the requests. The sources are plugins |
| `hoardstuff/connections/` | Keys and accounts for them, per person, family or server |
| `hoardstuff/jobs/` | Work that happens by itself |
| `hoardstuff/backups/` | Making, keeping, downloading and putting back backups |
| `hoardstuff/serving.py`, `hoardstuff/worker.py` | How gunicorn starts over for a backup, serves http and https, and copes with slow visitors |
| `hoardstuff/card_games/` | What differs between card games, from [the package of each](https://github.com/raetha/hoardstuff-marketplace/blob/dev/docs/card-games.md) |
| `hoardstuff/plugins/` | The interfaces for [services](https://github.com/raetha/hoardstuff-marketplace/blob/dev/docs/services.md) and for plugins that add features, and running them (`docs/architecture.md`, "Plugins with features") |
| `hoardstuff/importing/` | Bringing in a list: reading files, by plugin or as a plain spreadsheet, the pages, saving, and looking up the rest |
| `hoardstuff/tracking/` | What each person makes of a thing, and the number a thing has at other services |
| `hoardstuff/exporting/` | Collections as JSON, YAML, CSV and XLSX files |
| `hoardstuff/templates/`, `hoardstuff/static/` | Pages, the stylesheet, the script and fonts |
| `docker/` | The image and its entry point |
| `scripts/` | Tests, release notes, test-build numbering, the monthly rebuild, the image smoke test, attacking a server with requests that never end, timing the pages, looking through every page in a browser, translations |
| `docs/guide/` | The guide for people who use or run HoardStuff, on the website and on GitHub |
| `site/` | The website's own parts: its front page, page frame, styles and what makes the demo work |
| `examples/` | Compose files for people who install a published image; `databases/` has SQLite, PostgreSQL and MariaDB, each with Valkey; `internet/` has one for each proxy, for a server that is open to the internet |

## Everyday loop

```sh
bash scripts/run_tests.sh             # makes .venv the first time
export HOARDSTUFF_DEBUG=1
.venv/bin/python manage.py migrate
.venv/bin/python manage.py demo       # everything on, with sample collections; alex or robin, look-around
.venv/bin/python manage.py runserver
```

`docker compose up -d --build` runs it as a container instead, built from your source by the `compose.yaml` at the top.

Data goes to `data/`, which git ignores. It takes Python 3.15, as in the image; where that isn't installed, `run_tests.sh` gets it with [uv](https://docs.astral.sh/uv/).

## Testing

- Tests use sample answers from each source and never the network.
- `HOARDSTUFF_DATABASE_URL=postgres://… bash scripts/run_tests.sh` runs them on another database.
- `.venv/bin/python scripts/test_together.py` has several people change the same things at the very same moment, and checks that nothing is lost. Run it after a change to how something is saved, with `HOARDSTUFF_DATABASE_URL` for another database. See "Several people at once" in [architecture.md](architecture.md).
- `scripts/test_image.sh <image> sqlite|postgres|mariadb` starts a built image as a new user would and checks that data survives replacing the container. With sqlite it also gets a certificate from [Pebble](https://github.com/letsencrypt/pebble), Let's Encrypt's test server.

### Listening

Orca is free and reads Chromium on Linux: `apt install orca speech-dispatcher espeak-ng`, start Chromium with `--force-renderer-accessibility`, and then `orca`. On Windows NVDA is free, and macOS and phones have their own. Go through a page with the arrow keys, H for headings, L for lists and T for tables, and listen to what happens after each press. The rules are in the [architecture](architecture.md), "Accessibility".

## Migrations

Whoever runs a test build keeps their database from one build to the next. So a migration that is on `dev` never changes again.

1. Change the models and run `.venv/bin/python manage.py makemigrations`. Give the file a name that says what it does.
2. Put its name, without `.py`, in the `latest.txt` beside it. Two branches that both add a migration to an app then conflict in git, instead of leaving `dev` with two that don't know of each other.
3. If things that exist already need a value in the new column, fill it in the same migration with `RunPython`, using `apps.get_model` and `.objects.using(schema_editor.connection.alias)`. Without the second, a backup of PostgreSQL or MariaDB, which makes a new database beside the one in use, runs it on the one in use.
4. Run `.venv/bin/python scripts/test_upgrade.py origin/dev`. It makes the sample collections with `dev`, brings that database up to date with your branch, and checks it.

When `latest.txt` conflicts, delete your migration, take `dev`'s version of the file, merge, and run `makemigrations` again.

`scripts/check_migrations.py` finds a migration that was changed and a `latest.txt` that is behind. CI runs both scripts, the second on all three databases.

Remove a column or table that isn't used any more, also one that never was. A migration that does so deletes what is in it on every server that follows `dev`, but on nobody else's until the release.

### In a release

What `dev` does between two releases are steps, and only servers that follow `dev` go through them. A release has one migration for each app that changed, made by comparing the last release with now. So a table that came and went never exists, and a column that was dropped and wanted back after all is never dropped. The steps are then removed.

`.venv/bin/python scripts/release_migrations.py make X.Y.Z` writes them, on the release branch only. It keeps renames, and takes data steps (`RunPython`) along, after what is new and before what is dropped. It prints what a person has to settle:

- **What it deletes or cuts off** is listed in the migration's `deletes`. Ask the owner about each, write down why, and say it in the changelog, so that people know before they update.
- **Data steps** were written for the step before them. Read each as if it ran on the last release's data. Take out what only put right something that `dev` did.
- **A column that can't be empty** and has no default needs a value for the rows that are there.

A release's migration never changes once it is out. Someone who skips releases runs them one after the other.

`replaces` in it names the steps. A database that has run all of them is left as it is. One that has run only some is refused when HoardStuff starts, before anything is changed, and needs the last test build once first (`structure.refuse_halfway`).

`scripts/test_release.py` rehearses this in CI on every change and all three databases, with the migrations as they would be made now, or the release's own when they are here. A new database, one of the last release, one of the first and one of the newest test build have to end up with the same tables, columns, keys and indexes. No row or value may be gone that `deletes` doesn't list, and nothing may log a warning or an error. Values are only compared where the sample collections have some. Until there is a release, an old build stands in for one: remove `STAND_IN` and what uses it after the first.

## Translations

A folder in `hoardstuff/locale/` is a language: it shows up in the lists by itself (`hoardstuff/languages.py`). To add one, or to bring it up to date after the text changed, run `bash scripts/translate.sh de` with its code. That needs GNU gettext. Translate the `.po` files it writes and run it again to try them. Only those are committed: the image compiles them, and doesn't build when a translation lost a placeholder. What isn't translated shows in English.

Text that people see is marked where it is written:

- **Pages:** `{% translate "…" %}`, or `{% blocktranslate trimmed %}` when there are values or tags in the sentence, with `count` for one and many. They need no `{% load %}`. Keep a sentence whole, since other languages put its parts in another order.
- **Python:** `_("… %(name)s") % {"name": …}`, never an f-string. Take `gettext_lazy` for what is made when the app starts, such as labels, and for what is passed to an email, which may go to someone who speaks another language. Otherwise `gettext`.
- **Scripts:** `gettext("…")`, which `app.js` provides.
- **Not marked:** the log, commands, what is saved in the database, and the column names in exported files, which have to be read back in by a server in any language.

- **The words of the built-in types**, their fields and their choices are in their packages, and so are their translations. They are compared with, and people can type their own. So they are kept in English everywhere, and translated where they are shown: `{{ name|said:type }}` in a page, `said(name, type)` in Python (`hoardstuff/inventory/wording.py`), and `{{ field.called }}` for the name of a field. Always say which type it is about, where that is known: two types can use one English word for things that other languages tell apart. `{{ kind|counted:total }}` says “1 book” or “3 books”.
- **Days** are written as `|date:_("j F Y")`, so that a translation can put the parts in another order.

`scripts/check_words.py` finds text that isn't marked, and the tests run it. What it takes for text and isn't gets `# not shown` at the end of its line. Given the folder of a plugin or a service, it looks there.

### Translations of packages

Each type, theme, plugin and service brings its own, so that they can change without a new version of HoardStuff: `locale/de.po` in its folder, in the marketplace's repository. That is the same form as HoardStuff's own, so every tool for translators opens it, but nobody compiles it. This makes the file, or brings it up to date:

```sh
python -m hoardstuff.packages --language de ../hoardstuff-marketplace/features/decks
```

It works on all packages of a repository at once too, and without a code after `--language` it renews every file that is there. A translation that would break a page is refused when the package is checked. The packages' texts aren't in HoardStuff's own files, and `scripts/translate.sh` leaves them out. How it works is in [the architecture](architecture.md#languages).

A language shows up in the lists once HoardStuff itself has it. Packages can have theirs before that.

### Trying it without a translation

`python scripts/made_up_language.py` makes a language called “Xx”, for a server that you start after it. HoardStuff's own texts then stand between ⟦ and ⟧ and those of packages between ⟪ and ⟫, so whatever has neither can't be translated. Add `--remove` to take it away again. Git ignores what it writes.

## The built-in types and themes

They are in [hoardstuff-marketplace](https://github.com/raetha/hoardstuff-marketplace), and `hoardstuff/packages/included/` is a copy. To change one:

1. Change it there and give it a higher version. `python -m hoardstuff.packages ../hoardstuff-marketplace`, from this folder, says whether it is right.
2. Once that is committed, run `.venv/bin/python scripts/get_packages.py ../hoardstuff-marketplace` here and commit what it changed.

Test builds need no new copy: a push to the marketplace's `dev` makes a test version of what changed, and they find it in the marketplace ("The marketplace" in [architecture.md](architecture.md)). To try that from this folder, start HoardStuff with `HOARDSTUFF_BUILD=0.1.0-dev.0`. A type or theme comes by itself within a day, or at once with **Look for new versions now**.

Servers take the change over when they start. No migration is needed. Never rename a field's key: things keep their details under it.

## The barcode reader

Dependabot doesn't see `hoardstuff/static/vendor/zxing-wasm/`. To update it, run `npm pack zxing-wasm@<version>`, copy `dist/iife/reader/index.js` to `reader.js` and `dist/reader/zxing_reader.wasm` to `reader.wasm`, and put the version in `LICENSE.txt`. The two files have to come from the same version. Then scan something with a phone.

The same goes for `hoardstuff/static/vendor/tesseract-wasm/`, which reads the small print of cards. Take `lib.js`, `tesseract-core.wasm` and `tesseract-worker.js` from `npm pack tesseract-wasm@<version>`, and put the version in `LICENSE.md`. Then scan a Magic card with a phone.

## The image

`docker/Dockerfile` builds in one stage and copies the result into an empty image, so nothing removed is left in an earlier layer. Rules to keep:

- **Up to date:** every build runs `apk upgrade`, and CI passes a new `REFRESH` each time so that it isn't taken from the cache.
- **Only what runs:** no shell, pip, apk or download tools. `docker exec` therefore only runs Python. The list of Alpine packages in `/lib/apk/db` stays for scanners, which still count busybox although it is gone.
- **Few rights:** it starts as root only to hand `/data` to `PUID` and `PGID`, then runs as that user with no capabilities. The Compose files make everything but `/data` and `/tmp` read-only and drop every capability except the four that takes. `scripts/test_image.sh` runs with the same limits, and again as another user with none, so code that writes elsewhere fails there.
- **Traceable:** published images carry a list of their contents (SBOM) and how they were built (provenance).

A new Python version changes the Dockerfile, the workflows, `.ruff.toml`, `.grype.yaml` and `run_tests.sh` together; `tests/test_repository.py` checks that.

## The website

<https://raetha.github.io/hoardstuff/> holds the guide and a demo. `scripts/build_site.py` builds all of it into `build/site`; look at it with `python3 -m http.server -d build/site`.

- **The guide** is `docs/guide/*.md`. To add a page, write it there and link it in `docs/guide/README.md`, which is also the menu. Link other files relatively, so that the page works on GitHub too, and link the demo by its full address, and a collection in it by name, such as `demo/film-night/`.
- **The demo** is saved from the app: every page that Alex can reach after `manage.py demo`. New pages, fields and looks appear in it by themselves, and new kinds of things once the `demo` command adds some. Searching and collection filters work, from lists written down while building. A new filter works by itself if it is a `<select>` in the collection page's search form.
- **The front page** takes its features and install steps from the README. The logo, icon, colours and type are the app's own.

The picture at the top of the README, `docs/images/home.png`, is a screenshot of the first page after `manage.py demo`, light, 1280 by 1500 pixels at twice the density. Make a new one when that page looks different.

There is no wiki: these pages change in the same pull request as what they describe, and the tests check every link in them.

## Branches and releases

| Branch | What goes there | What a push does |
| --- | --- | --- |
| `main` | One squash-merged commit per release. Never pushed to directly. | Releases `VERSION` if it isn't tagged yet and there is no `DRAFT` file; resets `dev` to `main`. |
| `dev` | Adopted work, and Dependabot's updates. | Publishes the test image, if anything in the image changed. |
| `try/<topic>` | Experiments, branched from `dev`. | Nothing by itself; open a pull request into `dev` to run CI. |

Day to day:

1. Claude runs `dev`: small, settled changes go straight onto it, larger ones through `try/<topic>` and a pull request that Claude squash-merges once CI is green. A change that needs the owner's decision waits on its branch. No pull request is ever a draft, since a session can't mark one ready and GitHub won't merge it: one that waits says so in its description.
2. `VERSION` in `hoardstuff/__init__.py` is the expected next version. The first change after a release sets it, and a later one that calls for more raises it.
3. Each change users would notice adds a line under `## [Unreleased]` in `CHANGELOG.md`. One that comes from someone else's pull request, or from a fix in their issue, credits them there: `thanks to @login ([#N](link))`. The squash into `main` can drop their commit, and GitHub names everyone whom the notes of a release mention as its contributors.

Releasing, only when the owner asks:

1. Do a full review and record it in [audits.md](audits.md). Run `python3 scripts/check_needs.py all`, and `python3 scripts/check_coins.py` in the marketplace's repository, and do what they say. The first downloads the models (7.6 GB) and measures whether they still take what people are told.
2. On `release/X.Y.Z` off `dev`, rename `## [Unreleased]` to `## [X.Y.Z] - YYYY-MM-DD` with a fresh empty `## [Unreleased]` above it. For the first release, delete `DRAFT`, drop the prototype note from the README, and change `IMAGE_TAG:-dev` to `IMAGE_TAG:-latest` in the Compose files and `IMAGE_TAG=dev` to `IMAGE_TAG=latest` in the `.env.example` files (`grep -rl IMAGE_TAG examples`). A test fails until they agree. The install steps stay as they are. Check the notes: `python3 scripts/release_notes.py notes X.Y.Z`.
3. On the same branch, settle the database ("In a release", above). Add no migration to `dev` from here until the release is out.
   1. Run `.venv/bin/python scripts/release_migrations.py unused`, and look for tables and columns that nobody uses. Drop them on `dev` first, with a step.
   2. Check that the newest test build has all of `dev`'s migrations. Whoever has an older one needs it.
   3. Run `.venv/bin/python scripts/release_migrations.py make X.Y.Z`, do what it prints, and read each file. What deletes people's data needs the owner's yes, and a warning in the changelog.
   4. Run `.venv/bin/python scripts/test_release.py`.
4. Open a pull request into `main` titled "HoardStuff X.Y.Z" with that section as its description.
5. The owner tries the test build and squash-merges. CI publishes the image, tag and GitHub release, and resets `dev`.

### Repository settings

For the owner, once:

- **Settings → Rules → Rulesets:** one for `main`, the default branch, enforcement **Active**: no deletion, no force pushes, a pull request before merging, squash only. Require the status check `CI passed`, and code scanning results from CodeQL.
- **Settings → General → Pull Requests:** squash merging only, and **Automatically delete head branches**.
- **Settings → Branches → classic rule for `dev`:** nothing required, deletions not allowed, force pushes allowed.
- **Code security:** CodeQL default setup.
- **Settings → Pages → Build and deployment → Source:** GitHub Actions. Then **Settings → Environments → github-pages → Deployment branches and tags:** add `dev`, which publishes the website until the first release. `main` does after that.
- **Settings → General → Features:** untick Wikis, since the guide is in `docs/guide/`.
- After the first test build, **Packages → hoardstuff → Package settings:** make it public, so it can be pulled without signing in.

### What CI does

`.github/workflows/build.yml`: on every push and pull request, the changelog check, ruff, an audit of what ships, the tests on all three databases, several people changing the same things at once on each, and the image built for amd64 and arm64, smoke-tested and scanned. `CI passed` waits for all of them and is the one check `main` requires. A push to `dev` that changes the image publishes `dev` and `<version>-dev.<n>`, where `<n>` counts that version's test builds (`scripts/dev_build.py`). A push to `main` releases and then runs `sync-dev`.

`.github/workflows/rebuild.yml`, on the 1st of each month: builds the latest release again with that day's Alpine packages, Python 3.15 and dependencies' dependencies. If anything changed and the new image passes the smoke tests on amd64 and arm64, `latest` and `X.Y` move to it, and it gets a tag of its own, `X.Y.Z.<n>`. The release's code and pinned packages stay the same, and so does `X.Y.Z`. It also publishes a new test build from `dev`. Until there is a release, that is all it does. Problems are reported in an issue. For an urgent fix, run it by hand; "dry run" publishes nothing. It runs `main`'s copy, so it starts once it is on `main`.

`.github/workflows/sources.yml` asks the real lookup sources a few questions, weekly and when the lookup code changes. It isn't part of `CI passed`, since a source that is down says nothing about this code. Sources that want a key are only asked when the repository's Actions secrets have it, under the name of the environment variable (`HOARDSTUFF_TMDB_KEY` and so on, all in the workflow). They are only used to look things up, the script takes them out of what it prints, and a pull request from a fork gets none.

`.github/workflows/site.yml` publishes the website on a push to `dev` until the first release, and to `main` after it. It has the plain Compose file too, at `/compose.yaml`, which the install steps download. The tests build it too, so a change that breaks it can't merge.

`.github/workflows/cards.yml` makes the list that servers recognize cards by (`scripts/card_pictures.py`), and puts it in the release `card-pictures`, which isn't a version of HoardStuff: leave it there. It runs weekly from `main`, and until that has the code, on a push to `dev` when the list is over a week old. The first run looks at about 150,000 pictures and takes some three hours. Later ones only look at new cards. A new game counts from the next run, which can be started by hand. When the fingerprint changes, raise `FORM` and the number in `ADDRESS` in `lookup/pictures.py`, and in `LIST` in the workflow.
