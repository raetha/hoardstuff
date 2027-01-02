"""The types, themes, services and plugins in a backup: signed ones come back, and code without a signature only after
a yes of its own."""

import json

import pytest
from django.core.management import call_command

from hoardstuff import backups, packages
from hoardstuff.backups import asking, making, restoring, sealing
from hoardstuff.market import arriving, beginning
from hoardstuff.packages import installed, signing
from tests.test_backups import data  # noqa: F401, a fixture
from tests.test_market import KEY, market, newer, renamed  # noqa: F401, a fixture
from tests.test_restoring_in_the_browser import (  # noqa: F401, fixtures
    PASSWORD,
    RESTORE,
    URL,
    _packed,
    _put_in,
    _sent,
    _zip,
    alex,
    quick,
    server,
)

pytestmark = pytest.mark.django_db(transaction=True)
PILES = "Piles 1.0.0 (piles)"


@pytest.fixture(autouse=True)
def allowed(data, monkeypatch):  # noqa: F811
    monkeypatch.setattr(installed, "data", lambda: data)
    monkeypatch.setattr(signing, "KEYS", (signing.other_half(KEY),))
    monkeypatch.setenv("HOARDSTUFF_UNSIGNED_PLUGINS", "true")


@pytest.fixture
def made(data, book, market, tmp_path):  # noqa: F811
    """A backup of a server with a plugin, a service and a theme of each kind, which are gone from it since."""
    newer(market)
    arriving.from_marketplace("decks")
    arriving.take(renamed(tmp_path, "themes", "harbour", "lagoon", "theme.json"))
    arriving.take(renamed(tmp_path, "features", "decks", "piles", "plugin.json"), trusted=True)
    installed.choose(on={"tmdb": False, "lagoon": True, "piles": True}, held={"harbour": "1.0.0"})
    made = making.make("when asked")
    for folder in (installed.root(), installed.unsigned()):
        restoring.shutil.rmtree(folder)
    return made


def _ready(alex, name) -> str:  # noqa: F811
    alex.post(RESTORE, {"name": name})
    return alex.get(RESTORE).text


def _say_yes(alex, **more) -> None:  # noqa: F811
    assert alex.post(RESTORE, {"key": asking.now()["key"], "sure": "1", **more}).status_code == 503
    _put_in()


def _used() -> dict:
    return {key: one.origin for key, one in packages._every().items() if one.origin != "included"}


@pytest.mark.parametrize("yes", [True, False])
def test_everything_is_as_it_was(made, alex, server, yes):  # noqa: F811
    page = _ready(alex, made.name)
    assert f"Bring back these plugins too: {PILES}" in page and "can't be used here" not in page
    _say_yes(alex, **({"code": "1"} if yes else {}))
    assert _used() == {"decks": "signed", "lagoon": "own"} | ({"piles": "own"} if yes else {})
    assert packages._every()["decks"].spec["version"] == "1.5.0"
    now = installed.choices()
    assert now["decided"] and {*now["on"]} == packages.usual().keys() - {"tmdb"} | {"lagoon", "piles"}
    assert now["held"] == {"harbour": "1.0.0"}


def test_it_isnt_offered_where_such_code_isnt_allowed(made, alex, server, data, monkeypatch):  # noqa: F811
    monkeypatch.delenv("HOARDSTUFF_UNSIGNED_PLUGINS")
    page = _ready(alex, made.name)
    assert "set HOARDSTUFF_UNSIGNED_PLUGINS" in page and PILES in page and 'name="code"' not in page
    _say_yes(alex, code="1")
    assert not (data / "unsigned").exists()


def test_those_that_came_since_go(made, alex, server, tmp_path):  # noqa: F811
    arriving.take(renamed(tmp_path, "features", "decks", "heaps", "plugin.json"), trusted=True)
    _ready(alex, made.name)
    _say_yes(alex, code="1")
    assert set(_used()) == {"decks", "lagoon", "piles"}
    assert (backups.every()[0].path / "unsigned/heaps-1.0.0").is_dir()


def test_an_older_backup_leaves_them_alone(made, alex, server, tmp_path):  # noqa: F811
    """It doesn't say which there were. What is in it all the same, somebody put there."""
    arriving.take(renamed(tmp_path, "features", "decks", "heaps", "plugin.json"), trusted=True)
    about = restoring.making.json.loads((made.path / "backup.json").read_text())
    said = {key: value for key, value in about.items() if key != "unsigned" and not key.startswith("seal")}
    (made.path / "backup.json").write_text(restoring.making.json.dumps(said))
    (made.path / sealing.LIST).unlink()
    assert PILES not in _ready(alex, made.name)
    _say_yes(alex, code="1")
    assert set(_used()) == {"decks", "lagoon", "heaps"}


@pytest.mark.parametrize("said", [None, {"off": ["decks"], "on": ["about-makers"], "held": {}}])
def test_one_from_when_all_was_on_brings_that_back(book, alex, server, data, said):  # noqa: F811
    """On a server that started with nothing on. Types, loans and lists are in the database, which comes back whole."""
    choices = installed.root() / installed.CHOICES
    if said:
        installed.write(choices, json.dumps(said))
    made = making.make("when asked")
    installed.write(choices, json.dumps({"on": [], "held": {}}))
    _ready(alex, made.name)
    _say_yes(alex)
    beginning.settle()
    usual = packages.usual().keys()
    assert {*installed.choices()["on"]} == (usual - {"decks"} | {"about-makers"} if said else usual)


def test_what_cant_be_used_is_told(made, alex, server, data, monkeypatch):  # noqa: F811
    """Such as one that only a test build believes, or that somebody changed."""
    (data / sealing.KEY).unlink()
    (made.path / sealing.LIST).unlink()
    code = made.path / "packages/decks-1.5.0/features/decks/__init__.py"
    code.write_text(code.read_text() + "\n")
    wrong = made.path / "unsigned/piles-1.0.0/features/piles/plugin.json"
    wrong.write_text("{}")
    page = _ready(alex, made.name)
    assert "can't be used here: decks 1.5.0, piles 1.0.0" in page and 'name="code"' not in page
    _say_yes(alex, code="1")
    assert set(_used()) == {"lagoon"} and packages._every()["decks"].origin == "included"


def test_compiled_code_stays_behind(made, data):  # noqa: F811
    hidden = "packages/decks-1.5.0/features/decks/__pycache__/__init__.cpython-315.pyc"
    for place in (made.path, data):
        (place / hidden).parent.mkdir(parents=True)
        (place / hidden).write_bytes(b"x")
    assert hidden not in _packed_names(making.make("when asked"))
    (made.path / sealing.LIST).unlink()
    (data / sealing.KEY).unlink()
    restoring.prepare(made.path)
    assert not list((data / ".restoring").rglob("__pycache__"))


def _packed_names(made) -> set:
    return {path.relative_to(made.path).as_posix() for path in made.path.rglob("*")}


@pytest.mark.parametrize("yes", [True, False])
def test_the_command_says_what_it_does(made, capsys, yes):
    call_command("restore", made.name, unsigned_plugins_too=yes)
    assert ("add --unsigned-plugins-too" in capsys.readouterr().out) != yes
    assert ("piles" in _used()) == yes


def test_a_damaged_backup_never_brings_any(made, capsys):
    (made.path / "media/covers/one.webp").unlink()
    call_command("restore", made.name, even_if_changed=True, unsigned_plugins_too=True)
    assert set(_used()) == {"decks", "lagoon"}
