"""The website builds from this app and guide. The build itself fails on a link that leads nowhere."""

import json
import sys
from pathlib import Path

import pytest

from hoardstuff.inventory.models import Collection

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import build_site  # noqa: E402


@pytest.mark.django_db
def test_the_website_builds(tmp_path):
    build_site.build(tmp_path)
    assert f"{build_site.URL}compose.yaml" in (tmp_path / "guide/install.html").read_text()
    assert "image: ghcr.io/raetha/hoardstuff:" in (tmp_path / "compose.yaml").read_text()
    demo = tmp_path / "demo"
    home = (demo / "index.html").read_text()
    assert "Film night" in home and "csrfmiddlewaretoken" not in home
    things = json.loads((demo / "search/things.json").read_text())
    assert any("the hobbit" in thing["text"] for thing in things)
    # What a public page hides must not be in the demo's data for it either.
    public = (demo / "shared" / build_site.PUBLIC / "index.html").read_text()
    assert "demo-filters" in public and "living room" not in public.lower()
    films = Collection.objects.get(name="Film night")
    assert "Living room" in (demo / f"collections/{films.pk}/view-list/index.html").read_text()
    assert f"../collections/{films.pk}/" in (demo / "film-night/index.html").read_text()


def test_a_link_that_leads_nowhere_fails(tmp_path):
    (tmp_path / "index.html").write_text('<a href="gone.html">Gone</a> <a href="#part">Part</a>')
    with pytest.raises(build_site.BadSite, match="gone.html"):
        build_site.check(tmp_path)
