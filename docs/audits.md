# Audits

Reviews of the whole project. Repeat before a release and whenever the owner asks for a full review; record each one below, newest first.

## Checklist for a full review

The general checklist is the owner's `repo-review` skill. This project adds:

1. **Access:** every address in `hoardstuff/urls.py` that takes a collection or item is in `_pages` in `tests/test_collections.py`, for each role, and every address that takes a list in `tests/test_lists.py`.
2. **Lookups:** `python3 scripts/check_sources.py` with the keys set, and compare the answers with the samples in `tests/test_lookup.py`.
3. **Databases:** the tests and `scripts/test_image.sh` on SQLite, PostgreSQL and MariaDB.
4. **Performance:** time the home page, a collection and a search with 5,000 items in one collection, and count their queries. On a session machine at 0.1.0, with SQLite: home 37 ms, the others under 15 ms.
5. **Interface:** every page at 390 and 1280 pixels, light and dark, with the longest titles.

6. **Image:** the rules under "The image" in the [guide](development.md) still hold.
7. **Audit exceptions:** each `--ignore-vuln` in `.github/workflows/build.yml` still applies, and so does each exception in `.grype.yaml`. Drop CVE-2026-137940 once Pillow has a fixed version.

No full review has been done yet.
