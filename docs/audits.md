# Audits

Reviews of the whole project. Repeat before a release and whenever the owner asks for a full review; record each one below, newest first.

## Checklist for a full review

The general checklist is the owner's `repo-review` skill. This project adds:

1. **Access:** every address in `hoardstuff/urls.py` that takes a collection or item is in `_pages` in `tests/test_collections.py`, for each role, every address that takes a list in `tests/test_lists.py`, and every address that takes a wish list in `tests/test_wishes.py`, which also checks that its owner never sees gifts.
2. **Lookups:** `python3 scripts/check_sources.py` with the keys set, and compare the answers with the samples in `tests/test_lookup.py`.
3. **Databases:** the tests and `scripts/test_image.sh` on SQLite, PostgreSQL and MariaDB.
4. **Performance:** `python3 scripts/measure.py`, and again with 10,000. Compare with the figures of the last review below: times differ between machines, but the number of queries shouldn't grow with the size.
5. **Interface:** every page at 390 and 1280 pixels, light and dark, with the longest titles.
    - **Accessibility:** run [axe-core](https://github.com/dequelabs/axe-core) on every page in every theme and with colours of the server's own, at 320 and 1280 pixels, and use the main pages with only a keyboard. It reports columns in charts as too narrow, which is known (`docs/architecture.md`, "Accessibility").
6. **Image:** the rules under "The image" in the [guide](development.md) still hold.
7. **Audit exceptions:** each `--ignore-vuln` in `.github/workflows/build.yml` still applies, and so does each exception in `.grype.yaml`. Drop CVE-2026-137940 once Pillow has a fixed version.
8. **Security, as a stranger on the internet:** run it with gunicorn as `docker/entrypoint.py` does, and try connections that send half a request, on both ports; a huge upload to `/login/`; many names and addresses at the sign-in page; a public collection's page with odd and very long searches, page numbers and picture names; and a new server without its setup code.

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
10. **Leftovers:** none found.
11. **Structure:** sound. `inventory/views.py` is the one large file, to be split when something big is added there.
12. **As people see it:** fixed. Every page at 390 and 1280 pixels, light and dark, with the longest titles. Long words made nine pages wider than a phone, and the table of types was broken.
13. **Workflow:** as it should be. For the owner: Wikis are still on in the repository's settings.
14. **Before a release:** 0.1.0 is still right. The changelog's long list has to become a short announcement.
15. **Record:** this.

Anyone could put someone in their family unasked, and then see where that person keeps new things. People are asked first now.

For later: many machines together can still keep a server busy, which a proxy with limits helps against.
