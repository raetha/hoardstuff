"""What each type can do is said in one place, so that another type can have the same."""

import re
from pathlib import Path

import pytest

from hoardstuff.inventory import features
from hoardstuff.inventory.builtin_types import BUILTIN_TYPES
from hoardstuff.inventory.models import CollectionType
from hoardstuff.inventory.shelf_views import SORTS
from hoardstuff.tracking.models import WORDS
from hoardstuff.tracking.progress import NEW_WORDS

CODE = Path(features.__file__).parent.parent
KINDS = "|".join(kind for kind in CollectionType.Lookup.values if kind not in ("none", "barcode"))
# A type that is asked for by what it is looked up as, in a page or in code.
NAMED = re.compile(rf"""lookup [=!]= ["']({KINDS})["']|lookup [=!]= \S*Lookup\.(?!NONE|BARCODE)[A-Z]+""")


def test_nothing_asks_which_type_it_is():
    asked = []
    for path in [*CODE.rglob("*.py"), *CODE.rglob("*.html")]:
        asked += [f"{path.relative_to(CODE)}: {found[0]}" for found in NAMED.finditer(path.read_text())]
    assert not asked


def _all():
    for spec in BUILTIN_TYPES:
        yield spec["slug"], features.of(spec["lookup"], spec["shape"])


@pytest.mark.parametrize(("slug", "has"), _all())
def test_what_a_type_names_is_there(slug, has):
    assert has.progress in {"", *WORDS} and set(WORDS) == set(NEW_WORDS)
    assert has.sorted_by in SORTS
    assert has.places in ("", "coins", "stamps")
    assert has.editions in ("", "printings", "covers")
    assert set(has.found_by) <= {"title", "maker", "year", "number", "publisher"}
    assert has.uncounted in ("", "past the set", "no pieces", "not albums")
    assert has.named_by_title in ("always", "titled", "never")


def test_a_type_that_someone_made_has_what_it_is_looked_up_as():
    own = CollectionType(slug="own", name="My cards", lookup="cards", shape="box")
    assert own.has.decks and own.has.recognized and not own.has.flat
    assert own.series_label == "Series"
    assert not CollectionType(slug="pens", name="Pens", shape="object").has.decks


def test_asking_the_database():
    assert features.looked_up_as("recognized") == {"cards"}
    assert features.looked_up_as("quiet") == {"cards", "comics", "lego", "sportscards"}
