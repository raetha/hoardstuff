"""Whoever follows a link to somewhere else keeps the page they were on: it opens in a new tab."""

import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

from build_site import ROOT, URL, to_html  # noqa: E402

LINK = re.compile(r"<a\s[^>]*>")
OUTSIDE = re.compile(r'rel="noreferrer|href="(https?:|\{\{ repo)')
TEMPLATES = [*(ROOT / "hoardstuff").rglob("*.html"), *(ROOT / "site").glob("*.html")]


@pytest.mark.parametrize("path", TEMPLATES, ids=lambda path: path.name)
def test_links_in_templates(path):
    for link in LINK.findall(path.read_text()):
        assert not OUTSIDE.search(link) or 'target="_blank"' in link, link


def test_links_in_the_guide():
    text = f"[Out](https://example.org/) [In]({URL}demo/) [Keys](keys.md)"
    page, _ = to_html(text, "docs/guide/x.md", "guide/x.html")
    out, demo, keys = LINK.findall(page)
    assert 'target="_blank"' in out
    assert "target" not in demo + keys
