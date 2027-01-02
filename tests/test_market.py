"""The marketplace: what is signed, what may be added, which version is used, and its pages."""

import importlib.util
import io
import json
import marshal
import shutil
import zipfile
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat
from django.contrib.messages import get_messages
from django.urls import reverse
from django.utils import translation

from hoardstuff import VERSION, extras, packages, siteconfig
from hoardstuff.accounts import two_step
from hoardstuff.inventory.models import CollectionType
from hoardstuff.lookup.http import SourceError
from hoardstuff.market import arriving, catalog, listing, updates
from hoardstuff.packages import checking, installed, releasing, signing
from hoardstuff.plugins import loading

KEY, OTHER, TESTER = (
    Ed25519PrivateKey.generate().private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()).decode()
    for _ in range(3)
)


@pytest.fixture(autouse=True)
def data(tmp_path, monkeypatch):
    monkeypatch.setattr(signing, "KEYS", (signing.other_half(KEY),))
    monkeypatch.setattr(installed, "data", lambda: tmp_path / "data")
    monkeypatch.setattr(packages, "USED", "")
    (tmp_path / "data").mkdir()
    return tmp_path / "data"


@pytest.fixture
def market(tmp_path, monkeypatch):
    """A marketplace with a few of ours. Call it to release what is in its folder, which this server can then get."""
    source, there = tmp_path / "market", {}
    for one in ("themes/harbour", "features/decks", "services/tmdb", "collections/books"):
        shutil.copytree(packages.INCLUDED / one, source / one, ignore=shutil.ignore_patterns("__pycache__"))
    before, numbers = None, iter(range(1, 100))

    def release(key=KEY):
        nonlocal before
        out = tmp_path / f"out-{(number := next(numbers))}"
        new = releasing.release(source, out, number, key, before)
        before = json.loads((out / "list.txt").read_bytes().partition(b"\n")[2])
        there[listing.ADDRESS] = (out / "list.txt").read_bytes()
        there.update({f"{releasing.HOME}/{number}/{one.name}": one.read_bytes() for one in out.glob("*.zip")})
        return new

    release.source, release.there = source, there
    monkeypatch.setattr(listing, "download", lambda address, most: there[address])
    return release


def say(folder, file, **words):
    (folder / file).write_text(json.dumps(json.loads((folder / file).read_text()) | words))


def zipped(section, key, folder=None, base="") -> bytes:
    folder, out = folder or packages.INCLUDED / section / key, io.BytesIO()
    with zipfile.ZipFile(out, "w") as file:
        for name in signing.fingerprints(folder):
            file.write(folder / name, f"{base}{name}")
    return out.getvalue()


def renamed(tmp_path, section, key, name, file, **words):
    """One of ours under another name, as somebody else could make it."""
    folder = tmp_path / "own" / name
    shutil.copytree(packages.INCLUDED / section / key, folder, ignore=shutil.ignore_patterns("__pycache__"))
    say(folder, file, package=name, name=name.title(), **words)
    return zipped(section, name, folder, f"{name}/")


# ---- releasing


def test_a_release_has_what_is_new(market):
    assert len(market()) == 4 and market() == []
    say(market.source / "themes/harbour", "theme.json", version="1.1.0", changes="Deeper blues.")
    assert market() == ["Harbour 1.1.0: Deeper blues."]
    found = listing.get()
    assert [one.number for one in found.packages["harbour"].versions] == ["1.1.0", "1.0.0"]
    assert "/1/harbour-1.0.0.zip" in found.packages["harbour"].versions[1].address  # where it came with


def test_the_list_speaks_other_languages(market, db, monkeypatch):
    """So that people can read about a package before it is here."""
    folder = market.source / "themes/harbour"
    (folder / "locale").mkdir()
    about = json.loads((folder / "theme.json").read_text())["about"]
    (folder / "locale/de.po").write_text(
        f'msgid "Harbour"\nmsgstr "Hafen"\n\nmsgid "{about}"\nmsgstr "Blau."\n', encoding="utf-8"
    )
    say(folder, "theme.json", version="1.1.0")
    market()
    assert "locale" not in json.loads(market.there[listing.ADDRESS].partition(b"\n")[2])["packages"]["books"]
    listed = listing.get().packages["harbour"]
    entry = catalog.Entry("harbour", "themes", None, listed, False)
    with translation.override("de"):
        assert (entry.name, entry.about) == ("Hafen", "Blau.")
    assert entry.name == "Harbour"


def test_what_cannot_be_released(market):
    books = market.source / "collections/books/collection.json"
    was = json.loads(books.read_text())
    more = {"key": "smell", "label": "Smell", "kind": "text"}
    books.write_text(json.dumps(was | {"fields": [*was["fields"], more]}))
    market()
    say(market.source / "themes/harbour", "theme.json", about="Other words.")
    say(market.source / "features/decks", "plugin.json", version="0.9.0")
    books.write_text(json.dumps(was | {"version": "2.0.0"}))
    with pytest.raises(checking.Problems) as wrong:
        market()
    said = "\n".join(wrong.value.found)
    assert "harbour: it changed" in said and "decks: version 0.9.0 is lower" in said and "books: smell can't" in said


@pytest.fixture
def as_a_test_build(monkeypatch):
    """This server runs a test build, which knows both keys. Here they are one."""
    monkeypatch.setattr(packages, "TESTS", True)
    monkeypatch.setattr(signing, "TESTS", True)
    monkeypatch.setattr(listing, "TESTS", True)
    monkeypatch.setattr(signing, "TEST_KEYS", (signing.other_half(TESTER),))


def test_versions_for_testing(tmp_path, market, data, db, monkeypatch, as_a_test_build):
    def make(number, when, before=None):
        out = tmp_path / f"test-{number}"
        new = releasing.test(market.source, out, number, TESTER, before, when=lambda _folder: when)
        for one in out.iterdir():
            address = listing.ADDRESS if one.name == "list.txt" else f"{releasing.HOME}/testing/{one.name}"
            market.there[address] = one.read_bytes()
        return new, json.loads((out / "list.txt").read_bytes().partition(b"\n")[2])

    monkeypatch.setattr(packages, "_copied_at", lambda: "2612270900")
    new, first = make(1, "2612270800")
    assert len(new) == 4 and packages._every()["harbour"].spec["version"] == "1.0.0-dev.2612270900"
    say(market.source / "themes/harbour", "theme.json", about="Other words.")  # and no new version
    new, second = make(2, "2612271000", first)
    assert new == ["Harbour 1.0.0-dev.2612271000"] and len(second["packages"]["harbour"]["versions"]) == 2
    monkeypatch.setattr(packages, "EVERY", packages._every())
    listing.get()
    assert [one.key for one in catalog.every() if one.update] == ["harbour"]
    arriving.from_marketplace("harbour")
    assert packages._every()["harbour"].spec["about"] == "Other words."
    monkeypatch.setattr(packages, "_copied_at", lambda: "2612271100")  # the next build has a newer copy
    assert packages._every()["harbour"].origin == "included"
    # A release of HoardStuff has none of it, whatever is still in its data folder.
    for module in (packages, signing, listing):
        monkeypatch.setattr(module, "TESTS", False)
    listing._kept.cache_clear()
    assert packages._every()["harbour"].spec["version"] == "1.0.0" and listing.latest().number == 0
    with pytest.raises(signing.NotSigned):
        signing.check_package(
            data / "packages/harbour-1.0.0-dev.2612271000", "themes", "harbour", "1.0.0-dev.2612271000"
        )


def test_two_test_versions_in_a_minute(tmp_path, market):
    releasing.test(market.source, tmp_path / "a", 1, TESTER, when=lambda _folder: "2612271000")
    before = json.loads((tmp_path / "a" / "list.txt").read_bytes().partition(b"\n")[2])
    say(market.source / "features/decks", "plugin.json", about="More.")
    new = releasing.test(market.source, tmp_path / "b", 2, TESTER, before, when=lambda _folder: "2612271000")
    assert new == ["Decks 1.0.0-dev.2612271001"]


def test_test_versions_of_everything_again(tmp_path, market):
    releasing.test(market.source, tmp_path / "a", 1, TESTER, when=lambda _folder: "2612271000")
    before = json.loads((tmp_path / "a" / "list.txt").read_bytes().partition(b"\n")[2])
    new = releasing.test(market.source, tmp_path / "b", 2, TESTER, before, lambda _folder: "2612271000", every=True)
    assert len(new) == 4 and "Decks 1.0.0-dev.2612271001" in new


def test_a_test_version_is_never_released(market):
    say(market.source / "features/decks", "plugin.json", version="1.0.1-dev.2612271000")
    with pytest.raises(checking.Problems, match="three numbers"):
        market()


def test_which_version_is_newer():
    order = ["1.0.0", "1.0.1-dev.9", "1.0.1-dev.2612271000", "1.0.1", "1.0.10"]
    assert sorted(reversed(order), key=installed.number) == order


# ---- the list


def test_only_a_signed_list_counts(market):
    market(OTHER)
    with pytest.raises(SourceError, match="isn't from the marketplace"):
        listing.get()
    market()
    market.there[listing.ADDRESS] = market.there[listing.ADDRESS].replace(b"harbour", b"harbous")
    with pytest.raises(SourceError, match="isn't from the marketplace"):
        listing.get()
    assert listing.latest().packages == {}


def test_a_package_cannot_be_given_as_the_list(market):
    """Both are signed with the same key, so what is signed says which it is."""
    said = b'{"format": 1, "number": 9, "made": "", "packages": {}}'
    market.there[listing.ADDRESS] = signing.sign(signing.PACKAGE, said, KEY) + b"\n" + said
    with pytest.raises(SourceError, match="isn't from the marketplace"):
        listing.get()


def test_an_older_list_is_not_used(market):
    market()
    old = market.there[listing.ADDRESS]
    market()
    listing.get()
    market.there[listing.ADDRESS] = old
    with pytest.raises(SourceError, match="older"):
        listing.get()
    assert listing.latest().number == 2


def test_without_a_key_nothing_is_asked(monkeypatch):
    monkeypatch.setattr(signing, "KEYS", ())
    with pytest.raises(SourceError, match="isn't open yet"):
        listing.get()


def test_before_the_first_release_there_is_no_list(monkeypatch):
    monkeypatch.setattr(listing, "getting", lambda *_args: nullcontext(SimpleNamespace(status_code=404)))
    with pytest.raises(SourceError, match="isn't open yet"):
        listing.get()
    with pytest.raises(SourceError, match="404"):  # a package has to be where the list says
        listing.download(f"{listing.HOME}download/1/decks-1.0.0.zip", 100)


# ---- which version is used


def newer(market, version="1.5.0", **words):
    say(market.source / "features/decks", "plugin.json", version=version, **words)
    market()
    listing.get()


def test_a_newer_version_is_used_and_one_can_go_back(market, data):
    newer(market)
    arriving.from_marketplace("decks")
    assert packages.changing()
    decks = packages._every()["decks"]
    assert (decks.spec["version"], decks.origin) == ("1.5.0", "signed") and data in decks.folder.parents
    installed.choose(held={"decks": packages.INCLUDED_VERSIONS["decks"]})
    assert packages._every()["decks"].origin == "included"


def test_a_newer_one_with_hoardstuff_wins(market, monkeypatch):
    newer(market, "0.9.0")
    arriving.from_marketplace("decks")
    assert packages._every()["decks"].origin == "included"
    installed.choose(held={"decks": "0.9.0"})
    assert packages._every()["decks"].spec["version"] == "0.9.0"


@pytest.mark.parametrize("harm", ["change", "add", "remove", "statement", "signature"])
def test_what_was_changed_on_the_disk_does_not_run(market, data, harm):
    newer(market)
    arriving.from_marketplace("decks")
    place = data / "packages" / "decks-1.5.0"
    code = place / "features/decks/__init__.py"
    if harm == "change":
        code.write_text(code.read_text() + "\n")
    elif harm == "add":
        (code.parent / "more.py").write_text("")
    elif harm == "remove":
        next(code.parent.glob("templates/*")).unlink()
    elif harm == "statement":
        (place / signing.SIGNED).write_text((place / signing.SIGNED).read_text() + " ")
    else:
        (place / signing.SIGNATURE).unlink()
    assert packages._every()["decks"].origin == "included"


def test_compiled_code_never_runs(market, data):
    """Python runs what it finds in __pycache__ instead of the code beside it, and that isn't signed."""
    newer(market)
    arriving.from_marketplace("decks")
    code = data / "packages/decks-1.5.0/features/decks/__init__.py"
    hidden = Path(importlib.util.cache_from_source(code))
    hidden.parent.mkdir()
    bad = compile("raise SystemExit('it ran')", str(code), "exec")
    unchecked = (1).to_bytes(4, "little") + bytes(8)  # says that nobody has to compare it with the code
    hidden.write_bytes(importlib.util.MAGIC_NUMBER + unchecked + marshal.dumps(bad))
    with pytest.raises(SystemExit):
        loading.load(code.parent, "tried")
    package = packages._every()["decks"]
    assert package.origin == "signed" and not hidden.exists()
    assert loading.load(package.folder, "tried")


def test_compiled_code_in_a_file_is_refused(market):
    newer(market)
    address = listing.latest().packages["decks"].newest.address
    out = io.BytesIO(market.there[address])
    with zipfile.ZipFile(out, "a") as file:
        base = next(name for name in file.namelist() if name.endswith("/__init__.py")).removesuffix("__init__.py")
        file.writestr(f"{base}__pycache__/__init__.cpython-315.pyc", b"x")
    with pytest.raises(arriving.Refused, match="odd names"):
        arriving.take(out.getvalue())


def test_both_signatures_have_to_be_right():
    ours, others = (signing.sign(signing.LIST, b"said", key).split() for key in (KEY, OTHER))
    signing.check(signing.LIST, b"said", b" ".join(ours))
    forged = [
        ours[:1],  # as if there were no second one
        ours[:2],
        [others[0], *ours[1:]],  # one of the two, by whoever can forge only that
        [ours[0], *others[1:]],  # right in itself, with a public key that isn't ours
        [ours[0], others[1], ours[2]],
        [b"?"],
        [],
    ]
    for parts in forged:
        with pytest.raises(signing.NotSigned):
            signing.check(signing.LIST, b"said", b" ".join(parts))
    # A key whose second half isn't known here yet
    signing.check(signing.LIST, b"said", b" ".join(ours), (signing.Key(signing.other_half(KEY).ed25519),))


def test_a_signed_one_cannot_pass_for_another_version(market, data):
    newer(market)
    arriving.from_marketplace("decks")
    (data / "packages/decks-1.5.0").rename(data / "packages/decks-9.0.0")
    assert packages._every()["decks"].origin == "included"


def test_the_last_versions_stay(market, data):
    for number in range(5, 10):
        newer(market, f"1.{number}.0")
        arriving.from_marketplace("decks")
    installed.choose(held={"decks": "1.5.0"})
    installed.tidy()
    assert [version for _s, version, _f in installed.there()["decks"]] == ["1.9.0", "1.8.0", "1.7.0", "1.5.0"]


def test_what_someone_chose_survives_a_damaged_file(data):
    installed.decide(keep=False)
    installed.choose(on={"decks": True}, held={"tmdb": "1.0.0"})
    assert installed.choices() == {"decided": True, "off": [], "on": ["decks"], "held": {"tmdb": "1.0.0"}}
    installed.choose(on={"decks": False}, held={"tmdb": None})
    assert installed.choices() == {"decided": True, "off": [], "on": [], "held": {}}
    for text in (
        "[]",
        "{",
        '{"on": 3, "held": {}}',
        '{"on": [], "held": []}',
        '{"held": {}}',
        '{"off": 3, "held": {}}',
    ):
        (data / "packages/choices.json").write_text(text)
        assert installed.choices() == {"decided": False, "off": [], "on": [], "held": {}}


# ---- adding from a file


def test_a_type_or_theme_from_anyone(tmp_path):
    package = arriving.take(renamed(tmp_path, "themes", "harbour", "lagoon", "theme.json"))
    assert (package.key, package.origin) == ("lagoon", "own")
    assert packages._every()["lagoon"].origin == "own"


def test_code_from_anyone_needs_the_setting_and_a_yes(tmp_path, data, monkeypatch):
    file = renamed(tmp_path, "features", "decks", "piles", "plugin.json")
    with pytest.raises(arriving.Refused, match="doesn't allow"):
        arriving.take(file, trusted=True)
    monkeypatch.setenv("HOARDSTUFF_UNSIGNED_PLUGINS", "true")
    with pytest.raises(arriving.Refused, match="Tick that you trust it"):
        arriving.take(file)
    arriving.take(file, trusted=True)
    assert packages._every()["piles"].origin == "own" and (data / "unsigned/piles-1.0.0").is_dir()
    monkeypatch.delenv("HOARDSTUFF_UNSIGNED_PLUGINS")
    assert "piles" not in packages._every()


def test_code_that_a_backup_brings_does_not_run(tmp_path, data, monkeypatch):
    """Not as a signed one, even where unsigned code is allowed."""
    monkeypatch.setenv("HOARDSTUFF_UNSIGNED_PLUGINS", "true")
    arriving.take(renamed(tmp_path, "features", "decks", "piles", "plugin.json"), trusted=True)
    (data / "unsigned/piles-1.0.0").rename(data / "packages/piles-1.0.0")
    assert "piles" not in packages._every()


def test_nobody_takes_the_name_of_one_of_ours(tmp_path, data):
    with pytest.raises(arriving.Refused, match="already"):
        arriving.take(zipped("themes", "harbour"))
    place = data / "packages/harbour-9.0.0/themes/harbour"
    place.mkdir(parents=True)
    shutil.copy(packages.INCLUDED / "themes/harbour/theme.json", place)
    say(place, "theme.json", version="9.0.0")
    assert packages._every()["harbour"].origin == "included"


def test_a_changed_file_is_refused(market, tmp_path):
    newer(market)
    address = listing.latest().packages["decks"].newest.address
    was = zipfile.ZipFile(io.BytesIO(market.there[address]))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as file:
        for name in was.namelist():
            file.writestr(name, was.read(name) + (b"\n# more" if name.endswith("__init__.py") else b""))
    market.there[address] = out.getvalue()
    with pytest.raises(arriving.Refused, match="was changed"):
        arriving.from_marketplace("decks")
    with pytest.raises(arriving.Refused, match="was changed"):
        arriving.take(out.getvalue(), trusted=True)


def test_another_package_than_asked_for_is_refused(market):
    newer(market)
    packs = listing.latest().packages
    market.there[packs["decks"].newest.address] = market.there[packs["tmdb"].newest.address]
    with pytest.raises(arriving.Refused, match="Another package"):
        arriving.from_marketplace("decks")


@pytest.mark.parametrize("name", ["../theme.json", "/etc/theme.json", "a/../../theme.json", ".hidden/theme.json"])
def test_odd_names_in_a_zip_file(name, data):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as file:
        file.writestr(name, (packages.INCLUDED / "themes/harbour/theme.json").read_bytes())
    with pytest.raises(arriving.Refused, match="odd names"):
        arriving.take(out.getvalue())
    assert not [one for one in (data / "packages").iterdir() if not one.name.startswith(".changed")]


def test_a_file_that_unpacks_to_far_more():
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as file:
        file.writestr("theme.json", b"0" * (arriving.MOST + 1))
    with pytest.raises(arriving.Refused, match="far more"):
        arriving.take(out.getvalue())
    with pytest.raises(arriving.Refused, match="damaged"):
        arriving.take(b"PK\x03\x04 not a zip file")


def test_one_for_a_later_hoardstuff_waits(market, tmp_path):
    newer(market, hoardstuff="99.0.0")
    listed = listing.latest().packages["decks"]
    assert len(listed.versions) == 1 and listed.newest is None
    with pytest.raises(arriving.Refused, match="newer HoardStuff"):
        arriving.from_marketplace("decks")
    with pytest.raises(arriving.Refused, match=r"needs HoardStuff 99\.0\.0"):
        arriving.take(renamed(tmp_path, "themes", "harbour", "lagoon", "theme.json", hoardstuff="99.0.0"))
    assert installed.number(VERSION)


# ---- once a day


def test_only_what_holds_no_code_is_updated_by_itself(market, db, monkeypatch):
    started = []
    monkeypatch.setattr(updates, "start_again", lambda: started.append(1))
    say(market.source / "themes/harbour", "theme.json", version="1.1.0")
    newer(market)
    updates.look_for_new_versions()
    assert set(installed.there()) == {"harbour"} and started
    assert [one.key for one in catalog.updates()] == ["decks", "harbour"]  # this process still has the old one


def test_it_can_be_turned_off(market, db):
    siteconfig.save("marketplace", "")
    market()
    updates.look_for_new_versions()
    assert listing.latest().number == 0


# ---- the pages


@pytest.fixture
def boss(client, django_user_model):
    client.force_login(django_user_model.objects.create_user("boss", "boss@example.org", is_staff=True))
    return client


@pytest.fixture
def sure(monkeypatch):
    monkeypatch.setattr(two_step, "confirmed", lambda request: True)


def test_only_administrators(client, django_user_model):
    client.force_login(django_user_model.objects.create_user("kid", "kid@example.org"))
    for address in (reverse("packages"), reverse("package", args=["decks"]), reverse("package_add")):
        assert client.get(address).status_code == 403
    assert client.post(reverse("package_change", args=["decks"]), {"do": "off"}).status_code == 403


def test_every_package_can_be_found(boss):
    page = boss.get(reverse("packages")).content.decode()
    for package in packages.EVERY.values():
        assert reverse("package", args=[package.key]) in page
    found = boss.get(reverse("packages"), {"q": "video games price"}).content.decode()
    assert reverse("package", args=["pricecharting"]) in found and reverse("package", args=["scryfall"]) not in found
    assert "Nothing here is like that" in boss.get(reverse("packages"), {"q": "zeppelins"}).content.decode()


def test_each_package_has_a_page(boss):
    for key in packages.EVERY:
        assert boss.get(reverse("package", args=[key])).status_code == 200
    assert (
        "Asks api.scryfall.com, and nothing else." in boss.get(reverse("package", args=["scryfall"])).content.decode()
    )
    assert boss.get(reverse("package", args=["nothing"])).status_code == 404


def test_subtypes_stand_under_their_type(boss):
    page = boss.get(reverse("packages"))
    types = {one.key: one for one in page.context["parts"][0][1]}
    assert [one.key for one in types["card-games"].within] == ["magic", "pokemon", "yu-gi-oh"]
    assert "magic" not in types and "Part of" not in page.text
    # By itself it says what it belongs to.
    alone = boss.get(reverse("packages"), {"q": "gathering"})
    assert [one.key for one in alone.context["parts"][0][1]] == ["magic"] and "Part of Collectible" in alone.text
    assert reverse("package", args=["magic"]) in boss.get(reverse("package", args=["card-games"])).text


def test_a_subtype_turns_its_type_on(boss, sure):
    CollectionType.objects.filter(slug="card-games").update(offered=False)
    installed.choose(on={"magic": False})
    page = boss.get(reverse("package", args=["magic"]))
    assert "which is off, so that is turned on too" in page.text
    assert 'value="card-games"' not in page.text  # nobody can leave it out
    boss.post(reverse("package_change", args=["magic"]), {"do": "on"})
    assert "magic" in installed.choices()["on"] and CollectionType.objects.get(slug="card-games").offered
    assert "turned on too" not in boss.get(reverse("package", args=["magic"])).text


def test_a_subtype_gets_a_type_that_is_not_here(market, db, monkeypatch, boss, sure):
    for key in ("card-games", "magic"):
        shutil.copytree(packages.INCLUDED / "collections" / key, market.source / "collections" / key)
    market()
    listing.get()
    here = {key: one for key, one in packages.EVERY.items() if key not in ("card-games", "magic")}
    monkeypatch.setattr(packages, "EVERY", here)
    boss.post(reverse("package_change", args=["magic"]), {"do": "get"})
    assert {"card-games", "magic"} <= set(installed.there())


def test_there_is_one_way_to_the_marketplace(boss):
    """In the menu. It isn't one of the settings, so it has no way back to them either."""
    main = boss.get(reverse("settings")).text.partition("<main")[2]
    assert reverse("packages") not in main
    assert "All settings" not in boss.get(reverse("packages")).text


def test_turning_one_off(boss, sure):
    answer = boss.post(reverse("package_change", args=["tmdb"]), {"do": "off"})
    assert answer.url == reverse("packages_wait") and packages.usual().keys() - {*installed.choices()["on"]} == {"tmdb"}
    assert "Restart HoardStuff" in boss.get(answer.url).content.decode()


def test_turning_a_type_off_needs_no_new_start(boss, sure):
    CollectionType.objects.filter(slug="stamps").update(offered=True)
    assert boss.post(reverse("package_change", args=["stamps"]), {"do": "off"}).url.endswith("/stamps/")
    assert not CollectionType.objects.get(slug="stamps").offered and not packages.changing()


def test_turning_several_on_or_off(boss, sure):
    CollectionType.objects.filter(slug__in=["card-games", "dvds"]).update(offered=False)
    installed.choose(on=dict.fromkeys(("magic", "scryfall", "tcgdex", "tmdb"), False))
    page = boss.get(reverse("packages_several"))
    assert 'value="scryfall"' in page.text
    answer = boss.post(reverse("packages_several"), {"was": ["decks", "harbour"], "ticked": ["harbour", "magic"]})
    # Its type comes along, and what would go with it is only said, unless it was turned off just now.
    assert CollectionType.objects.get(slug="card-games").offered and not CollectionType.objects.get(slug="dvds").offered
    assert packages.usual().keys() - {*installed.choices()["on"]} == {"decks", "scryfall", "tcgdex", "tmdb"}
    assert answer.url == reverse("packages_wait")
    said = [str(one) for one in get_messages(answer.wsgi_request)]
    assert any("Scryfall" in one and "TMDB" not in one and "Decks" not in one for one in said)


def test_several_has_the_features_of_hoardstuff_itself(boss, sure, monkeypatch):
    answer = boss.post(reverse("packages_several"), {"was": ["loans", "lists"], "ticked": ["lists"]})
    assert answer.url == reverse("packages") and not extras.is_on("loans") and extras.is_on("lists")
    boss.post(reverse("packages_several"), {"was": [], "ticked": ["loans"]})
    assert extras.is_on("loans")
    monkeypatch.setenv("HOARDSTUFF_LOANS", "true")  # the container's configuration decides, so there is no box
    page = boss.get(reverse("packages_several")).text
    assert 'value="loans"' not in page and 'value="lists"' in page


def test_types_alone_need_no_new_start(boss, sure):
    answer = boss.post(reverse("packages_several"), {"was": ["stamps"], "ticked": []})
    assert answer.url == reverse("packages") and not packages.changing()
    assert not CollectionType.objects.get(slug="stamps").offered


def test_it_asks_who_it_is_first(boss, monkeypatch):
    monkeypatch.setattr(two_step, "confirmed", lambda request: False)
    assert boss.post(reverse("package_change", args=["tmdb"]), {"do": "off"}).url == reverse("confirm")
    assert not installed.choices()["decided"]


def test_an_update_says_what_is_new(boss, sure, market):
    asks = json.loads((market.source / "services/tmdb/service.json").read_text())["websites"]
    more = {"version": "1.5.0", "changes": "Finds the music too.", "websites": [*asks, "music.example.org"]}
    say(market.source / "services/tmdb", "service.json", **more)
    market()
    listing.get()
    page = boss.get(reverse("packages")).content.decode()
    assert "Finds the music too." in page and ", music.example.org, and nothing else." in page
    assert "update in the marketplace" in boss.get(reverse("settings")).content.decode()
    boss.post(reverse("packages_update"), {"shown": "tmdb 1.4.0"})  # another came since
    assert "tmdb" not in installed.there()
    boss.post(reverse("packages_update"), {"shown": "tmdb 1.5.0"})
    assert "tmdb" in installed.there()


def test_going_to_another_version(boss, sure, market):
    newer(market, "0.8.0")
    boss.post(reverse("package_change", args=["decks"]), {"do": "version", "number": "0.8.0"})
    assert installed.choices()["held"] == {"decks": "0.8.0"} and "decks" in installed.there()
    boss.post(reverse("package_change", args=["decks"]), {"do": "version", "number": "3.0.0"})
    assert installed.choices()["held"] == {"decks": "0.8.0"}


def test_adding_a_file(boss, sure, tmp_path):
    def send(content):
        return boss.post(reverse("package_add"), {"file": io.BytesIO(content)})

    assert "Choose a file first." in boss.post(reverse("package_add")).content.decode()
    assert send(renamed(tmp_path, "themes", "harbour", "lagoon", "theme.json")).status_code == 302
    refused = send(renamed(tmp_path, "features", "decks", "piles", "plugin.json"))
    assert refused.status_code == 400 and "allow that" in refused.content.decode()
    wrong = send(renamed(tmp_path, "themes", "harbour", "pond", "theme.json", light={}))
    assert "has to have each of these colours" in wrong.content.decode()
