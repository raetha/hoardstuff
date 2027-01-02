"""What plugins add, through the API."""

import pytest

from hoardstuff.inventory.models import Item

from .test_api import Program
from .test_plugins_everywhere import CODE, install, shelfie, shelves  # noqa: F401

pytestmark = pytest.mark.django_db


@pytest.fixture
def program(people):
    return Program(people["robin"], changes=True)


def test_what_a_plugin_says_of_a_thing(program, shelves, shelfie):  # noqa: F811
    thing = Item.objects.get(title="Homogenic")
    assert program.get(f"items/{thing.pk}")["plugins"] == {"shelfie": {"said": None}}
    (found,) = program.get("items")["items"]
    assert found["plugins"] == {"shelfie": {"said": None}}
    program.get(f"items/{Item.objects.get(title='Emma').pk}", status=404)
    assert program.get("summary")["plugins"] == {"shelfie": {"makers": ["Björk"]}}


def test_a_plugin_has_no_say_in_the_version(program, shelves, tmp_path, monkeypatch):  # noqa: F811
    thing = Item.objects.get(title="Homogenic")
    before = program.get(f"items/{thing.pk}")
    install(monkeypatch, tmp_path)
    after = program.get(f"items/{thing.pk}")
    assert "shelfie" not in before["plugins"] and "shelfie" in after["plugins"]
    assert (
        before["version"]
        == after["version"]
        == program.get(f"collections/{shelves[0].pk}/versions")["versions"][str(thing.pk)]
    )


def test_a_plugin_that_fails_is_left_out(program, shelves, tmp_path, monkeypatch):  # noqa: F811
    text = CODE.replace('known = around.learned("maker", [thing.maker for thing in things])', "raise ValueError('no')")
    install(monkeypatch, tmp_path, text=text.replace("found = around.alike(by_maker)", "raise ValueError('no')"))
    assert "shelfie" not in program.get("items")["items"][0]["plugins"]
    assert "shelfie" not in program.get("summary")["plugins"]
