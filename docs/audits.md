# Audits

Reviews of the whole project. Repeat before a release and whenever the owner asks for a full review; record each one below, newest first.

## Checklist for a full review

The general checklist is the owner's `repo-review` skill. This project adds:

1. **Access:** every address in `hoardstuff/urls.py` that takes a collection or item is in `_pages` in `tests/test_collections.py`, for each role, every address that takes a list in `tests/test_lists.py`, and every address that takes a wish list in `tests/test_wishes.py`, which also checks that its owner never sees gifts.
2. **Lookups:** `python3 scripts/check_sources.py` with the keys set, and compare the answers with the samples in `tests/test_lookup.py`.
3. **Databases:** the tests and `scripts/test_image.sh` on SQLite, PostgreSQL and MariaDB.
4. **Performance:** `python3 scripts/measure.py`, and again with 10,000. Compare with the figures of the last review below: times differ between machines, but the number of queries shouldn't grow with the size. `HOARDSTUFF_MEASURE_DATABASE_URL` names an empty database of another kind to time.
5. **Interface:** every page at 390 and 1280 pixels, light and dark, with the longest titles.
    - **Accessibility:** run [axe-core](https://github.com/dequelabs/axe-core) on every page in every theme and with colours of the server's own, at 320 and 1280 pixels, and use the main pages with only a keyboard. It reports columns in charts as too narrow, which is known (`docs/architecture.md`, "Accessibility"). `scripts/check_pages.js` does this for every kind of page of the demo, in four themes, and also finds what would sound wrong in a screen reader, errors of our scripts, pages wider than the screen, and words that don't fit in their button, at the usual text size and at 200%. The tests can't find those. Listen to what changed with a real screen reader: messages, results and popups are only heard there (`docs/development.md`, "Listening").
    - **By hand:** change each selector above a collection, and nothing may move or go away. Try what works on photos with made-up ones too: a card, a spine and framed art, on a table and in the shape of a phone's photo.
6. **Image:** the rules under "The image" in the [guide](development.md) still hold.
7. **Audit exceptions:** each `--ignore-vuln` in `.github/workflows/build.yml` still applies, and so does each exception in `.grype.yaml`. Drop CVE-2026-137940 once Pillow has a fixed version.
8. **Security, as a stranger on the internet:** run it with gunicorn as `docker/entrypoint.py` does, and try connections that send half a request, on both ports (`python scripts/test_floods.py`, and again with `--count 1500`); a huge upload to `/login/`; many names and addresses at the sign-in page; a public collection's page with odd and very long searches, page numbers and picture names; and a new server without its setup code. Then with an account: files, titles and lines made to take all memory or time.
9. **Code scanning:** GitHub runs CodeQL on every push to `dev`, and its alerts can't be read from a session. The same scan in a session finds the same ones: CodeQL's `python-code-scanning.qls` and `javascript-code-scanning.qls` over the tracked files. Everything it finds is put right, also what does no harm, or stands in this table with the reason, and the owner dismisses it on GitHub. An open alert that is rated high holds the release pull request up.

| Left as it is | Why it does no harm |
| --- | --- |
| Clear-text logging, `plugins/web.py`, twice | Rebrickable wants a token in the address. `hide` takes it out before the address is logged, and `test_a_token_in_an_address_stays_out_of_the_log` checks that. |
| Prototype-polluting assignment, `static/vendor/tesseract-wasm/`, twice | A library, kept as its makers publish it. It takes messages only from our own page, which could do the same without it. |

## 2027-01-02, GitHub's first code scanning alerts

Not a full review: the 36 alerts of GitHub's first scan of `dev`, which began once `main` had a file in each language.

- **The same scan in a session** (CodeQL 2.27.7) finds the same 36, in the same lines. Workflows and the marketplace have none.
- **None could be used against anyone.** The slow patterns only get texts that were cut short before, old TLS versions were refused already, the redirects only led to pages of ours, and the tokens stayed out of the log.
- **32 put right all the same,** so that a new alert stands out: patterns in titles, seasons and box sets take a time that grows only with the text, TLS 1.2 is asked for by name, tokens and what goes to the log are kept apart when signing in, redirects are made from names of pages, the demo's filters only ever set fields, and five tests check whole texts instead of a part. 700,000 made-up titles give the same answers as before, apart from non-breaking spaces between season numbers, which are understood now.
- **4 left,** in the table above.
- **Why earlier reviews didn't say so:** they ran CodeQL, and the code of 2026-12-26 already gives 32 of these. The record only said that nothing it found holds, which left out how many there were and that GitHub would show each one to the owner. The checklist above asks for all of them now.

## 2026-12-27, screen readers

At the owner's request, after the new look, with the marketplace and the steps of a new server. Orca 46.1 with Chromium on Linux read the main pages, and Chromium's own tree of names was looked through for all 128 kinds of pages. axe-core had found nothing wrong on them.

- **Fixed, names:** spines were read as "DuneFrank Herbert", and shelves weren't lists. Dozens of links had the same name, such as a coin of each year. Tables had no names and rows no headings, 57 fields weren't tied to their help, and buttons such as "Add" and "Remove" didn't say what.
- **Fixed, what is said:** messages after a change, copying, counting up, corners moved with the arrow keys, and results in a popup were silent. A search read out everything it found.
- **Fixed, where one is:** pages that wait for the server loaded again every 2 to 20 seconds, which starts a screen reader over. The focus was lost when the camera opened or closed, when a row went away, and after each filter.
- **The look didn't change:** pictures of all 128 kinds of pages before and after, at 390 and 1280 pixels, are the same, apart from more details under each title in "Change several things".
- **Checks:** `scripts/check_pages.js` finds these now, and `tests/test_screen_readers.py` reads every template.
- **Not tried:** NVDA, JAWS, VoiceOver and TalkBack, and Firefox and Safari. The camera was tried with a made-up picture and without a screen reader, and the steps of a new server only in the tree of names. Not feasible: moving the corners of a cut without seeing the photo, though each step is read out.

## 2026-12-27, several people at once

Not a full review: one question from the owner, whether many people can be active at the same time without conflicts. `scripts/test_together.py` was written for it, with thirteen kinds of clash and a mix of everything by twelve people at once, on SQLite, PostgreSQL and MariaDB.

- **Before:** no database was damaged, but of the thirteen, eleven went wrong on at least one of the three. When two edited one book, the first one's changes were lost, every time. The same went for copies counted, and things moved or put away, while someone else saved. A book that was deleted for good could come back. Two places put inside each other both went out of sight. A group could end up with nobody who manages it, and the server with nobody who runs it. One request to borrow could become several loans. Some of these showed an error page instead.
- **Now:** none of it on any of the three. Where two really want something different, the form asks, or a page says that someone else was quicker.
- **Also found by it:** something put back from the bin could end up in a box that was in another box by then.
- **How:** "Several people at once" in [architecture.md](architecture.md).
- **Not covered:** the forms of plugins, such as a deck's name and type, where the last one to save is right. Not tried: more than twelve people at once, and a real household's connection.

## 2026-12-26, requests that never end

Not a full review: one finding of the review below, that half-sent requests keep everyone out of a server without a proxy.

- **Before:** with 300 half-sent requests held open, a visitor got no page within 30 seconds.
- **Now:** `scripts/test_floods.py` holds 300 connections open in ten ways, from the visitor's own address. The sign-in page takes 7 ms instead of 4 (18 over https), and 0.7 seconds at worst. With 1,500 it is 2.3 seconds at worst. On one core that is stopped three quarters of the time, a stand-in for a small computer, it is 1.6 seconds at worst.
- **Someone with a slow connection** at another address, who sends 300 kB or takes 5 MB in 5 seconds, still gets there during each attack. At the attacker's own address they can be cut off.
- **Speed without an attack:** pages as before. Large files go out several times as fast (5 MB, four at a time: 344 a second instead of 38), because they are sent in larger pieces. An upload of 150 MB takes as long as before.
- **Not tried:** a real Raspberry Pi, a real phone on a bad connection, and an attack over the internet.

## 2026-12-26, full review

At the owner's request, every step of the general checklist and all of the ones above, on `dev` at `b9a0e84`. What came since the last one: art and jewelry, expansions, LEGO sync, recognizing cards, keywords and phrases in pictures, automatic prices, decks, photos and copies of cards, cutting out, and one migration for each release.

1. **Pull requests and components:** none were open. Everything is on its newest version, the actions, base images, example proxies and the two libraries in `static/` too, except Markdown for the website, updated.
2. **Security:** fixed one. CodeQL (Python, JavaScript, workflows) finds nothing that holds, and pip-audit only CVE-2026-137940 in Pillow, still without a fix. All code since the last review was read. 30,000 odd requests and forms on a running server, as a stranger and as two people, gave one error: a search answered 500 when someone removed a thing at the very moment it was made. 200 MB to the sign-in page is refused at once. 300 half-sent requests still keep everyone out while they last, which is known (`architecture.md`, "What one person can use up"), so the changelog doesn't promise otherwise any more. Alerts on GitHub can't be read from a session.
3. **Correctness:** fixed.
    - Moving or joining copies of a card could lose some that were in a deck, or put together copies of which only one said something, such as its condition. Scanning cards into a box did the same.
    - A photo of a card, in the shape a phone takes them, was kept whole: its own edge passed for that of the card. Only cards that a source has a picture of were found.
    - The form for a video game stopped the scripts of its page with an error.
    - Choosing a color above a binder took the choice of sets away.

    The tests cover 96%. `dev` had no failed run since the last review. The databases other than SQLite and the image are tried in CI only.
4. **Tests and tooling:** `measure.py` times cards and decks too. `check_pages.js` is new: it opens every kind of page in a browser, since no test noticed the error in the form.
5. **Performance:** fixed. A card's page asked more for each copy, 159 questions at 20 copies, and now 47 for any number. Bringing in 1,000 expansions beside 5,000 games took 19 s and now 11.5. In milliseconds, on SQLite, with this many books, coins, games and cards each, so twice as many things in all as last time:

    | | 5,000 | 10,000 |
    | --- | --- | --- |
    | Home | 141 | 224 |
    | A collection | 63 | 96 |
    | A thing | 51 | 79 |
    | Search | 150 | 261 |
    | Search, everything | 347 | 910 |
    | Statistics | 267 | 657 |
    | A coin book | 34 | 42 |
    | Games | 179 | 372 |
    | What goes with a game | 232 | 542 |
    | Cards | 93 | 151 |
    | A card with many copies | 117 | 160 |
    | Decks | 180 | 237 |
    | A deck | 59 | 100 |
    | Filling a deck | 328 | 736 |
    | Export, JSON | 2,482 | 6,049 |
    | Export, Excel | 3,121 | 7,445 |

    Queries don't grow with the number of things. Filling a deck goes through the whole collection; leaving out what it doesn't show saved only a tenth, so it stays simple. Not measured: a real Raspberry Pi.
6. **Quality bar:** doesn't apply, since there is no outside one for this kind of project.
7. **Upstream:** nothing to change. Since October, an app at Trakt needs no paid account, only a confirmed GitHub one. Scryfall wants a name and an `Accept` header with each request, which we send. The live check of the sources passed on 26 December. The terms of the sources weren't read again.
8. **Translations:** every text is marked. English is the only language so far.
9. **Documentation:** the changelog's promise about half-sent requests is gone, and the picture in the README is new.
10. **Leftovers:** two unused arguments and two unused names in tests are gone. Nothing else was found.
11. **Structure:** fixed. Finding where two lines cross and where a point of a card lies in a photo was written out in both `cards.js` and `edition.js`, and the size of what is cut out was worked out by cutting it out. The rest still fits.
12. **As people see it:** fixed.
    - Text didn't follow the size set in the browser. It does now, and the layout with it.
    - Pressing + or − in a deck made the page jump to the card. It stays where it is.
    - Several buttons had a name for screen readers without the words that are on them, and a wide table couldn't be scrolled with the keyboard.

    axe-core on 366 pages of two people, at 320, 390 and 1280 pixels, in every theme, light and dark, finds nothing more, nor is any page wider than the screen, also with text at 200%. The main pages work with only a keyboard, with forced colors and without motion. Tried by hand: photos of cards, framed art and spines (made-up ones), decks, moving copies, changing several things, scanning by number, undoing, and exporting everything and bringing it back. **Not tried:** Safari, Firefox, a screen reader, a real phone and its camera, and real accounts at other services.
13. **Workflow:** follows `repo-workflow`, with the settings on GitHub as they should be.
14. **Before a release:** this isn't one. A trial release and an upgrade of a database from `dev` work. Still open: Trakt's client ID for production.

## 2026-12-25, everything that comes from elsewhere

At the owner's request, after the review below: uploaded lists once more, answers of every service as if it had been broken into, sign-in services, pictures and downloads, and our own forms. Reviewed at `e69c2e9`, with the LEGO accounts, card pictures and keyword models that came since.

- **Covered before, and still right:** limits on the size and time of an answer, pictures only from public addresses and written anew, signed results, escaping on every page and a page policy without inline scripts, keys that never follow a redirect of an account's service, exports and backups, the model for keywords by its checksum, and sign-in that checks signatures and links nobody by name or email address.
- **Answers of services:** fixed.
    - Values of the wrong kind, half characters and numbers beyond the database's gave an error page when the thing was added, and could stop an account's sync. All now go through one check.
    - Links to a source weren't checked. The page policy already stopped `javascript:`, and now it isn't shown at all.
    - A lookup service could send HoardStuff on to any address, also in the home network and without https, and a key that isn't sent as a sign-in header went along. Little of the answer would have been shown.
    - An account's list that never ends would have held up everyone's syncing for ever, and a series with a billion seasons would have filled the memory.
    - Four patterns took more than 6 seconds for a title or series of 60,000 letters, while nobody else got an answer.
- **Uploaded lists:** nothing found that holds. The same check now goes over every record, and very long numbers are left out.
- **Sign-in services and email through Google:** fixed: some odd answers gave an error page. Nobody could get in with one.
- **Pictures, card list, models, shops' pages:** the card list is refused sooner when it says it is longer than it is. Shops' pages of 3 MB made to be slow take 1.4 seconds at most.
- **Our own forms:** fixed: error pages for a NUL on PostgreSQL, for row numbers of 20 digits on SQLite, and for an odd `next`. No text got onto a page as code, and no address led away.
- **How:** the tests that use a service ran 36 times with random changes in the answers, those that read a file 4 times with changes in the files, and 65,000 requests with odd values on each of SQLite and PostgreSQL, in every field of every form that was reached and at every address, as someone who runs the server. The lasting part of that is in the tests.
- **Not tried:** the real services, MariaDB with the odd requests, and plugins of others.

## 2026-12-25, what a tampered file can do

At the owner's request: backups first, then exports that are brought back, lists and other files people bring in, SQL across the project, and the open holes in the image's SQLite. Reviewed at `9266afb`.

- **Backups:** fixed.
    - A virtual table got past the check for one when its layout was written with a comment in it, and SQLite's own check of the file, which came first, ran its code. With the open holes in FTS5 that was a way to damage memory with a file. Now see "Putting one back" in `architecture.md`: strict reading, guards, and only rows are copied.
    - A backup held the server's secret key, and putting one back took over the key in it. Whoever had changed or only read a backup could make links that set a password for anyone who hadn't signed in since. The key now stays out, and older backups' keys are ignored.
    - On a disk that takes large and small letters for the same, `Database_url` in a backup could have named another database server. Worked out from the code, not tried on such a disk.
    - Nothing told that a backup was changed. Now a seal does.
    - The page named the first ten who run the server, by names they choose. An added administrator could stay out of sight. It now names all, with usernames, and who is new.
- **Exports, lists, spreadsheets, EPUB, CBZ and XML:** nothing found that holds. An export is read value by value and saved through the same rules as the forms. It names no accounts, roles or settings of the server, and shares only when that is ticked. Pictures are written anew, nothing from a zip file is written under its own name, and XML can't fetch files or grow without end.
- **SQL:** nothing found. Every query with something from outside goes through Django or as a parameter. The few that are put together have only names of our own tables, or names and numbers checked just before.
- **SQLite in the image:** 3.54.1, Alpine's newest for 3.25. 3.55.0 fixes more holes, and only Alpine's test branch has it, which we don't mix in. The known ones need SQL of an attacker's own, or a view, a virtual table, a generated column, the session extension or a changed layout. HoardStuff uses none of those and now refuses a file with them, so none is known to be reachable. Every build takes Alpine's newest package, and fails while a fixed one is missing.
- **Not tried:** SQLite with damaged files made by a fuzzer, and a Mac's or Windows computer's disk.

## 2026-12-25, expansions with their game (pull request 106)

Not a full review: the steps that fit this one change, with backups from the browser and undoing merged in.

- **Security:** all of the change was read. Its addresses are in the access tests for each role, a game that someone can't see isn't named to them, also not in the history, and a public page has none of it.
- **Correctness:** fixed. A backup of PostgreSQL or MariaDB failed, since the new migration filled the database in use instead of the backup's: a test now covers every migration. Games that Wikidata files under another name or kind weren't found. A test of who sees what failed now and then on random letters.
- **Performance:** fixed. A shelf of 5,000 games, four in five of them expansions, took 2.7 s and now 0.11. Bringing in 1,000 expansions into 1,000 games took 13.7 s and now 9.9, against 2.5 for books, since each looks for its game. `measure.py` times all of this from now on.
- **Accessibility:** axe-core finds nothing on the eleven pages that changed, light and dark, at 320 and 1280 pixels, and none scrolls sideways. Putting an expansion with its game works with only a keyboard. Only the usual theme was tried, and no screen reader.
- **Not tried:** BoardGameGeek and IGDB with real keys.

## 2026-12-25, putting backups back from the browser

Only pull request 100, with the steps of the general checklist that fit it, security above all. It was looked at again after the fixes of the full review below were merged in.

1. **Security:** nothing open. A backup that is sent is unknown content until someone says yes to it: only the files that a backup has are unpacked, never outside their folder, never as links, and never more than fits on the disk. A locked one can't ask for more memory than opening it needs. Only someone who runs the server and has just confirmed their sign-in gets to any of it. The password of a backup is never stored, logged or shown in a list of processes. The page says that whoever made a backup decides who can sign in afterwards.
2. **Correctness:** the tests pass on SQLite, PostgreSQL and MariaDB. Fixed on the way: copying into a MariaDB database that has things in it failed, also with the `restore` command. The container was killed at five moments after the yes, and a test stops it at every rename: each time it finished or went back at the next start. Locked files were opened with the real `age` program, and its files with ours.
3. **Performance:** a locked backup of 3.1 GB, in a container that may use 700 MB of memory, took 22 seconds to download, 20 to send, 23 to check, and closed HoardStuff for about 6.
4. **As people see it:** axe-core on each step, light and dark, at 380 and 1100 pixels, finds only that the page that waits for the check loads itself again every 3 seconds, as other waiting pages here do. Keyboard only, forced colours and text at 200% work.
5. **Not tried:** a real Raspberry Pi, Safari, Firefox and a screen reader.

## 2026-12-25, undoing changes (pull request 101)

Not a full review: the steps that fit this one change, made after the review below.

- **Security:** all of the change was read. Fixed: an export still had fields that were private before someone got a thing, which the history leaves out.
- **Correctness:** fixed. Scanning a thing that someone else moved to the same place at that moment gave an error. Tests pass on the three databases, and a database from `dev` upgrades.
- **Performance:** `measure.py` with 5,000 things beside `dev`: pages take as many queries and as long. Bringing in 1,000 things takes 3.0 s, and took 2.7. With 10,000 things, changing 2,000 takes 1.8 s and undoing it 2.0, and Recent changes opens in 0.06 s with 134,000 changes kept.
- **Accessibility:** axe-core on the new pages and the line with Undo, in four themes, light and dark, at 320 and 1280 pixels. Fixed: the names of some buttons didn't have the words on them. Undo works with only a keyboard. No screen reader was used.
- **Not looked at:** the other steps, which the review below did for everything else.

## 2026-12-25, everything before 0.1.0, after tags, views for each type and coin books

At the owner's request, the whole project with every step of the general checklist, with most care for what the review before could only do in part and for what came since (pull requests 94 to 99). Reviewed at `2fade6b`.

1. **Pull requests and versions:** none open at the start. Every package, the barcode reader and the proxy images are the newest. PostgreSQL 19 and MariaDB 13 are new major versions, held until their first patch release. The commits of the actions haven't changed since they were last compared with their tags.
2. **Security:** nothing found that holds. All code since the last review was read, and CodeQL (Python, JavaScript, workflows) and pip-audit ran: only CVE-2026-137940 in Pillow, in a part that isn't used, still without a fix. On a running server: strangers get nothing from the new addresses (tags, scanning, labels, coin books), an upload of 3 GB to the sign-in page is refused at once without using memory, guessing stops after 10 tries whatever address someone claims, odd values in every filter of a public page's address never gave an error or a slow answer, nor did they in the new pages with an account, and a new server shows nothing without its code. 60 half-sent requests still hold everyone up for half a minute (`architecture.md`, "What one person can use up"). Workflows were read again. Alerts on GitHub can't be read from a session.
3. **Correctness:** fixed.
    - The year or mint of a coin inside a set could be picked above a collection, and then found nothing.
    - A test took any three words with hyphens for a recovery code.

    The tests pass on SQLite, PostgreSQL and MariaDB, with a coverage of 96%. The image was built and tried in CI only: Alpine's packages can't be reached from here. `dev` had one failed run since the last review, fixed in the next push.
4. **Tests and tooling:** fixed. The website's build asked for each filtered list once for every page of a collection, which took 5 minutes, and now asks once: about a minute and a half. `measure.py` also times coins and coin books. Eleven test files had the same fixture. No fixture or helper is unused. The live check of the sources ran on 24 December and passed.
5. **Performance:** fixed. Four people who opened a coin book of 10,000 coins at the same time waited 14 seconds, and 18 for the page to start one. Now 0.7 and 0.9: what coins say is kept in memory. In milliseconds:

    | | SQLite, 5,000 books and as many coins | SQLite, 10,000 of each | MariaDB, 5,000 | PostgreSQL, 5,000 |
    | --- | --- | --- | --- | --- |
    | Home | 60 | 74 | 99 | 92 |
    | A collection | 48 | 68 | 90 | 61 |
    | A thing | 45 | 57 | 83 | 84 |
    | Search | 62 | 80 | 100 | 99 |
    | Search, everything | 127 | 222 | 173 | 150 |
    | Statistics | 131 | 208 | 139 | 140 |
    | A coin book, before | 185 | 241 | 239 | 143 |
    | A coin book, now | 27 | 27 | | |
    | Starting a coin book, before | 536 | 596 | 411 | 357 |
    | Starting a coin book, now | 76 | 74 | | |
    | Export, JSON | 1,913 | 3,856 | 2,293 | 2,061 |
    | Export, Excel | 3,384 | 5,035 | 3,769 | 2,719 |

    The MariaDB and PostgreSQL figures are from before the coin books got quicker. The same page can take half as long again from one run to the next. Queries don't grow with the number of things. Valkey changes little for one person. With gunicorn, four people who each open every main page with 10,000 things wait 5 seconds in all, where it was 25. One processor core is as quick for one person. Memory is 200 to 280 MB. Not measured: a real Raspberry Pi.
6. **Quality bar:** doesn't apply, since there is no outside one for this kind of project.
7. **Upstream:** nothing to change. Trakt now gives its lists of what was watched in pages and without seasons, which the plugin expects. Simkl's old way to link stops around April 2027, and we use the new one. MusicBrainz changes its search on 19 January 2027, in fields that we don't read. Scryfall allows two searches a second, and we ask one. BoardGameGeek's page on using its API was read again, and its "Powered by BGG" mark is in the footer now. The terms of the other sources weren't read again.
8. **Translations:** everything on screen is marked. A trial language with an accent on every vowel showed no English on 190 pages, other than names and what people typed.
9. **Documentation:** fixed. The guide gave a wrong example of a coin that doesn't say enough, and the README's picture was from the first day. All other pages were read and nothing else was found wrong. The names of settings and files in them, and all links, were checked against the code by script. The steps for getting keys weren't tried again at the services.
10. **Leftovers:** two unused arguments and two unused names in tests are gone. Nothing else was found.
11. **Structure:** fixed. The view of a collection's page had grown to 96 statements. How it is shown, the place and the person are functions of their own now. Copied code: no more than a few lines anywhere. `restoring.py`, 920 lines, is long but does one job.
12. **As people see it:** fixed.
    - Names on drawn coins ran into the drawing. A coin now has a rim.
    - In a forced-colours mode, such as Windows' contrast themes, places in a coin book that were filled looked empty.
    - On a collection of cards, the selectors moved when a game was picked.
    - The cover of a card is now called by its title and game, as it reads.

    axe-core on 190 pages in four themes and with a server's own colours, light and dark, at 320 and 1280 pixels finds nothing else that holds. With the longest names, no page is wider than the screen, also at 200%. The main pages work with only a keyboard, and nothing moves with reduced motion. Only Chromium was used, and no screen reader or real phone.
13. **Workflow:** as it should be, settings on GitHub included.
14. **Before a release:** 0.1.0 is still right. The changelog has to become a short announcement, the migrations one clean start, and Trakt needs a production client ID.
15. **Record:** this.

## 2026-12-24, everything before 0.1.0, with speed and structure first

At the owner's request, the whole project with every step of the general checklist, looking hardest for code that is written twice, designs that turned out wrong, and what makes a small machine wait. Reviewed at `b777f91`; the fixes are in pull requests 91, 92 and the one with this record.

1. **Pull requests and versions:** none open. psycopg went to 3.3.11; every other package, action, vendored script and proxy image is the newest, except that nginx's couldn't be checked. Each action's commit is the tag it claims.
2. **Security:** fixed.
    - A zip file with nothing in it but a long list of contents took six times its size in memory: a full 4 GB export would have needed more than 20 GB. It has a limit now, before the list is read.
    - Titles and lines with thousands of spaces in a row kept the one processor core busy for minutes, in which nobody got a page. Such texts are cut first.
    - A source that stopped halfway through an answer gave an error page, and one that sent a byte now and then could hold a thread for hours.

    All three needed an account or a source that misbehaves. As a stranger, tried on a running server: an upload of 3 GB to the sign-in page is refused after a few MB without using memory, guessing stops after 10 tries whatever address someone claims, odd searches and addresses on a public page never gave a server error, and a new server shows nothing without its code. 60 half-sent requests at once hold everyone up for half a minute, and someone who goes on can keep that up. That needs a proxy, as the guide says. CodeQL (Python, JavaScript, workflows) found nothing else that holds. pip-audit has only CVE-2026-137940 in Pillow, in a part that isn't used, and still without a fix. All workflows were read: permissions, pins and secrets are right. Alerts on GitHub can't be read from a session.
3. **Correctness:** 1,654 tests pass, and each fix above has one. Coverage is 96%. Tests on all three databases, the image and its smoke tests ran in CI only. `dev` failed twice since the last review: once a test looked for "Dune" and found it in a form's random letters, which now can't spell a word, and once an example named the wrong image, fixed in the next push.
4. **Tests and tooling:** the tests run on all cores. A test now finds a setting that the guide doesn't name; three were missing.
5. **Performance:** searching everything and statistics, the slowest pages, are 3 to 5 times as fast. In milliseconds, on SQLite:

    | | 5,000 things | 10,000 things | 10,000, last review |
    | --- | --- | --- | --- |
    | Home | 48 | 54 | |
    | A collection | 62 | 73 | |
    | A thing | 62 | 84 | |
    | Search | 99 | 128 | 103 |
    | Search, everything | 170 | 226 | 751 |
    | Statistics | 158 | 158 | 791 |
    | Export, JSON | | 3,672 | |
    | Export, Excel | | 4,961 | 2,698 |

    The first search after a change takes 311 with 10,000 things, and the first statistics 319. Queries don't grow with the number of things. Exports hold much more than they did. With gunicorn and 10,000 things: a search went from 0.90 to 0.12 seconds, four people with three searches each from 40 to 1.8 seconds (10.5 to 1.4 on one core), a page of 120 covers from 1.07 to 0.42, and memory from 290 to 183 MB. Adding a second edition from the same results asks no source for them again. PostgreSQL is about as quick. Not measured: a real Raspberry Pi, MariaDB, and Valkey.
6. **Quality bar:** doesn't apply, since there is no outside one for this kind of project.
7. **Upstream:** the sources that need no key answer as expected in the live check. TMDB, BoardGameGeek, IGDB, Metron and Google Books weren't tried, for want of keys. The sources' terms weren't read again.
8. **Translations:** everything on screen is marked (`scripts/check_words.py`). There is only English, so there are no other languages to compare.
9. **Documentation:** fixed. The README said that each person turns off types, which administrators do for everyone; three settings and five folders weren't named; the backlog waited for a privacy page that is there.
10. **Leftovers:** two unused arguments and two unused names in tests are gone. Nothing else was found.
11. **Structure:** fixed. `inventory/views.py`, 939 lines that other parts borrowed from, is now a file for each task, with access, searching and looking up in modules of their own (`architecture.md`, "Where things are in the code"). Public links, page numbers and reading an answer from a service are each written once. This made the code clearer, not shorter: little was really written twice.
12. **As people see it:** fixed. axe-core on 80 pages in four themes and with colours of a server's own, light and dark, at 320 and 1280 pixels: buttons now carry the name that a voice command would use. Columns in charts stay as they are, which is known. With the longest names, five pages were wider than the screen. Main pages and a popup work with only a keyboard. Selectors keep their place on every page; on Statistics, the figures between two of them take as many lines as they need. Only Chromium was used, and no screen reader.
13. **Workflow:** as it should be, settings on GitHub included.
14. **Before a release:** 0.1.0 is still right. The changelog's long list has to become a short announcement, and the migrations one clean start (`development.md`, "Branches and releases").
15. **Record:** this.

For later, in the backlog: a quicker "Add", quicker exports, and a limit on unfinished requests for each address.

## 2026-12-23, accessibility

At the owner's request, since the review below had no such step. axe-core 4.14.1 on 50 pages, by role of whoever runs the server, at 320, 390 and 1280 pixels, light and dark, and then by keyboard and in a simulated Windows contrast theme. No screen reader was used.

Contrast, labels and headings were already right on every page. Fixed: changing a filter with the arrow keys loaded a new page at each press; there was no way to skip the menu; Escape didn't close it; two search areas and a table column had no name; the chosen view was only told apart by a pale colour; words on some cover colours could fall just short (4.2 instead of 4.5); Windows contrast themes hid spines, bars and wall colours. Known and left: columns in charts, which have a table beside them.

## 2026-12-23, everything built so far, before 0.1.0

At the owner's request, the whole project with every step of the general checklist, and security first: HoardStuff as a server that is open to the internet from someone's home. Reviewed at `7a8c423`, later with account deletion (`f85d246`), and with copies, lists and the database setups (`e6aa5c5`).

1. **Pull requests and versions:** every Python package, action, scanner library and base image is the newest. Each action's commit is the tag it claims.
2. **Security:** fixed. Nobody got in. As a stranger it was possible to:
    - take a new server by making the first account before its owner. It now needs a code from the log.
    - stop it for everyone with a dozen half-sent requests, for as long as they stayed open. Now for seconds.
    - fill its memory with an upload to the sign-in page. Now 1 MB at most.
    - go on guessing passwords from many addresses, from one IPv6 connection, or at many names. All three are counted now.
    - make a public collection's page fail with a long search or an odd picture name.

    With someone's open browser it was possible to change other people's accounts without a password. That asks for one now. Covers could be asked for at any port, and told their server the contact address. The version showed to strangers. CodeQL (Python, JavaScript, workflows) found nothing else that holds: the old TLS versions it warns about are refused, which was tried. pip-audit has only CVE-2026-137940 in Pillow, in a part that isn't used, and there is no fix yet. Workflow permissions, pins and secrets are as they should be. The alerts on GitHub can't be read from a session.
3. **Correctness:** fixed, each with a test that failed before. Privacy, where features meet: a home-made type's private choice field showed on shared and public pages and could be filtered by; an imported location that was too long went into the notes, which managers outside the family can read; friends turned into a family gave its managers power over what others had shared; private details and other people's things went to a linked service. Others: one failing thing stopped all look-ups and refreshes after it, damaged pictures and a plugin's mistake gave an error page, and long numbers from a service weren't recognised again. Coverage is 96%. On `dev` two runs had failed, and both causes were fixed in the next push.
4. **Tests and tooling:** the check of who reaches which page left out several addresses. It now has all, and fails when a new one is missing.
5. **Performance:** good. With 5,000 things and SQLite, in milliseconds: home 27, a collection 32, its search 35, a thing 26, search 69, search with everything in it 381, statistics 388, places 13, export as JSON 815 and as Excel 1,389, importing 1,000 more 2,353. With 10,000: search 103, search with everything 751, statistics 791, Excel 2,698. The number of queries is the same. A list with all 5,000 takes about as long as a collection, also by its public link.
6. **Quality bar:** doesn't apply, since there is no outside one for this kind of project.
7. **Upstream:** the lookup sources answer as expected in the weekly check. TMDB, BoardGameGeek, IGDB and Google Books need keys, so they weren't tried.
8. **Translations:** don't apply, since there is only English. It is in the backlog.
9. **Documentation:** fixed. Several claims in the guide and the architecture no longer fitted the code.
10. **Leftovers:** two unused arguments and two unused names in tests are gone. Nothing else was found.
11. **Structure:** sound. `inventory/views.py` is the one large file, to be split when something big is added there.
12. **As people see it:** fixed. Every page at 390 and 1280 pixels, light and dark, with the longest titles. Long words made nine pages wider than a phone, and the table of types was broken.
13. **Workflow:** as it should be. For the owner: Wikis are still on in the repository's settings.
14. **Before a release:** 0.1.0 is still right. The changelog's long list has to become a short announcement.
15. **Record:** this.

Anyone could put someone in their family unasked, and then see where that person keeps new things. People are asked first now.

For later: many machines together can still keep a server busy, which a proxy with limits helps against.
