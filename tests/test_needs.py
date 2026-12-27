"""What a download needs is shown before it is turned on, by its size and never too low."""

import re
from pathlib import Path

import pytest
import requests
from django.core.cache import cache
from django.urls import reverse

from hoardstuff import needs
from hoardstuff.seeing import fetching


class Answer:
    is_redirect = False

    def __init__(self, status_code=200, **headers):
        self.status_code, self.headers = status_code, {name.replace("_", "-"): said for name, said in headers.items()}

    def __enter__(self):
        return self

    def __exit__(self, *gone):
        pass


@pytest.fixture(autouse=True)
def nothing_known(db):
    cache.clear()


@pytest.mark.parametrize(
    ("count", "up", "down"),
    [
        (0, "0 MB", "0 MB"), (1, "1 MB", "0 MB"), (8_419_776, "9 MB", "8 MB"), (378_218_220, "380 MB", "370 MB"),
        (995_000_000, "1 GB", "990 MB"), (1_711_561_002, "1.8 GB", "1.7 GB"), (12_345_000_000, "13 GB", "12 GB"),
    ],
)  # fmt: skip
def test_sizes_are_rounded_to_the_safe_side(count, up, down):
    assert (needs.size(count), needs.size(count, up=False)) == (up, down)


def test_the_guide_says_the_same():
    guide = Path("docs/guide/settings.md").read_text()
    for name, model in (("Small", "small"), ("Medium", "medium"), ("Large", "large")):
        rows = re.findall(rf"^ *\| {name} \| (.*) \|$", guide, re.MULTILINE)
        for row, half in zip(rows, (fetching.models(), fetching.readers()), strict=True):
            row, said = row.split(" | "), half[model].needs.said
            assert row[:3] == [said["download"], said["kept"], said["during"]] and row[4] == said["memory"]


def test_the_list_of_cards_is_measured_where_it_is(client, people, settings, tmp_path, monkeypatch):
    settings.DATA_DIR = tmp_path
    asked, answers = [], [Answer(Content_Length="20000000")]

    def get(url, **more):
        asked.append(url)
        if not answers:
            raise requests.ConnectionError
        return answers[-1]

    monkeypatch.setattr(requests, "get", get)
    client.force_login(people["alex"])
    where = reverse("sources")
    for _again in range(2):
        page = client.get(where).content.decode()
    assert "20 MB" in page and "260 MB" in page and len(asked) == 1
    for answer in (Answer(404), Answer(), Answer(Content_Length="a lot"), None):  # then what we measured counts
        cache.clear()
        answers[:] = [answer] if answer else []
        assert "15 MB" in client.get(where).content.decode()
    client.force_login(people["robin"])
    assert "Recognizing cards" not in client.get(where).content.decode()
