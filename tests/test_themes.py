import io
import re
from pathlib import Path

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from PIL import Image

from hoardstuff import siteconfig
from hoardstuff.accounts.models import User
from hoardstuff.colors import contrast, text_on
from hoardstuff.inventory.looks import SPINES, WALLS
from hoardstuff.siteconfig import branding

CSS = (Path(__file__).resolve().parent.parent / "hoardstuff/static/app.css").read_text()
COLOR = re.compile(r"--([a-z-]+):\s*light-dark\((#[0-9a-f]{6}),\s*(#[0-9a-f]{6})\)")

# What stands on what: words, and then lines and shapes that mean something.
WORDS = [
    ("ink", "bg"), ("ink", "panel"), ("soft", "bg"), ("soft", "panel"), ("bad", "bg"), ("bad", "panel"),
    ("on-bad", "bad"), ("on-accent", "accent"), ("on-bar", "bar"), ("on-show", "show"),
]  # fmt: skip
SHAPES = [("field", "bg"), ("bar-mark", "bar"), ("chart", "bg"), ("chart-hot", "bg")]


def _theme(name: str) -> str:
    return CSS.split(f'[data-theme="{name}"] {{', 1)[1].split("}", 1)[0]


def _unreadable(declared: str, words: float = 4.5, shapes: float = 3) -> list[str]:
    found = {name: pair for name, *pair in COLOR.findall(declared)}
    wrong = []
    for pairs, least in ((WORDS, words), (SHAPES, shapes)):
        for front, back in pairs:
            for i, mode in enumerate(branding.MODES):
                if (ratio := contrast(found[front][i], found[back][i])) < least:
                    wrong.append(f"{front} on {back}, {mode}: {ratio:.2f}")
    return wrong


def test_a_class_is_laid_out_once():
    """A page's own class with a name that is used elsewhere once broke the List view of every collection."""
    names = re.findall(r"^\.([\w-]+) \{[^}]*\bdisplay:", CSS, re.MULTILINE)
    assert len(names) > 50 and not {name for name in names if names.count(name) > 1}


@pytest.mark.parametrize("name", User.Theme.values)
def test_every_theme_can_be_read(name):
    assert _unreadable(_theme(name)) == []


def test_high_contrast_is_stronger():
    assert _unreadable(_theme("contrast"), words=7, shapes=4.5) == []


def test_themes_set_the_same_colours():
    names = [[found[0] for found in COLOR.findall(_theme(theme))] for theme in User.Theme.values]
    assert all(one == names[0] for one in names)
    declared = branding.style({key: option.default for key, option in siteconfig.OPTIONS.items()})
    assert {found[0] for found in COLOR.findall(declared)} == set(names[0])


@pytest.mark.parametrize("bar", ["#ffffff", "#000000", "#777777", "#d02020", "#ffe000"])
@pytest.mark.parametrize("buttons", ["#ffffff", "#000000", "#808080", "#0050ff", "#c0ff00"])
@pytest.mark.parametrize("backgrounds", [("#ffffff", "#000000"), ("#c0c0c0", "#3a1010"), ("#ffd0e0", "#102040")])
def test_a_servers_own_colours_can_always_be_read(bar, buttons, backgrounds):
    values = {}
    for mode, background in zip(branding.MODES, backgrounds, strict=True):
        assert branding.check_color(background, mode, "background") == background
        values |= {f"{mode}_bar": bar, f"{mode}_buttons": buttons, f"{mode}_background": background}
    declared = branding.style(values)
    assert _unreadable(declared) == []
    found = {name: pair for name, *pair in COLOR.findall(declared)}
    assert all(contrast(*pair) >= 3 for pair in zip(found["accent"], found["show"], strict=True))


def test_words_on_walls_and_spines_can_be_read():
    grays = [f"#{v:02x}{v:02x}{v:02x}" for v in range(256)]
    assert all(contrast(text_on(c), c) >= 4.5 for c in [*SPINES, *(wall[1] for wall in WALLS.values()), *grays])


# ---- choosing


def _root(client, address="/") -> str:
    return re.search(r"<html[^>]*>", client.get(address).text)[0]


def test_a_theme_is_kept_apart_from_light_and_dark(client, people):
    client.force_login(people["robin"])
    assert 'data-theme="hoardstuff" data-mode="auto"' in _root(client)
    client.post(reverse("account"), {"name": "Robin", "theme": "library", "mode": "dark"})
    assert 'data-theme="library" data-mode="dark"' in _root(client)


def _brand(client, **more):
    return client.post(reverse("look"), {
        "site_colors": "on", "light_bar": "#aa0000", "light_buttons": "#0050ff", "light_background": "#ffffff",
        "dark_bar": "#400000", "dark_buttons": "#80b0ff", "dark_background": "#101010",
    } | more)  # fmt: skip


def test_a_servers_colours_replace_the_themes(client, people):
    people["robin"].theme = "library"
    people["robin"].save()
    client.force_login(people["alex"])
    assert _brand(client).status_code == 302
    client.force_login(people["robin"])
    root = _root(client)
    assert 'data-theme="site"' in root and "--bar:light-dark(#aa0000,#400000)" in root
    page = client.get(reverse("account")).text
    assert 'value="contrast"' in page and 'value="harbour"' not in page
    # Not by asking for it directly either.
    client.post(reverse("account"), {"name": "Robin", "theme": "harbour", "mode": "auto"})
    client.post(reverse("account"), {"name": "Robin", "theme": "site", "mode": "light"})
    people["robin"].refresh_from_db()
    assert (people["robin"].theme, people["robin"].mode) == ("library", "light")
    siteconfig.save("site_colors", "")
    assert 'data-theme="library" data-mode="light"' in _root(client)


def test_high_contrast_stays_with_a_servers_colours(client, people, settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    client.force_login(people["alex"])
    _brand(client)
    client.post(reverse("account"), {"name": "Alex", "theme": "contrast", "mode": "auto"})
    root = _root(client)
    assert 'data-theme="contrast"' in root and "style=" not in root
    client.post(reverse("look"), {"site_colors": "on", "light_logo": _logo((255, 255, 255))})
    # Its bar is white, where a logo made for the server's bar may not show.
    assert "--logo-ground:light-dark(#aa0000,#400000)" in _root(client) and "--bg" not in _root(client)
    client.post(reverse("account"), {"name": "Alex", "theme": "site", "mode": "auto"})
    assert 'data-theme="site"' in _root(client)


@pytest.mark.parametrize(
    "wrong", [{"light_background": "#202020"}, {"dark_background": "#eeeeee"}, {"dark_bar": "red"}]
)
def test_colours_that_cannot_work_save_nothing(client, people, wrong):
    client.force_login(people["alex"])
    page = _brand(client, **wrong)
    assert "Nothing is saved yet" in page.text and 'aria-invalid="true"' in page.text
    assert not siteconfig.enabled("site_colors")


def test_a_bad_colour_in_the_container_gives_way(client, people, monkeypatch):
    monkeypatch.setenv("HOARDSTUFF_SITE_COLORS", "true")
    monkeypatch.setenv("HOARDSTUFF_LIGHT_BAR", 'red" onload="x')
    root = _root(client, reverse("login"))
    assert "--bar:light-dark(#ece6f0,#1f1428)" in root and "onload" not in root


def test_only_who_runs_the_server_changes_its_look(client, people):
    client.force_login(people["robin"])
    assert client.get(reverse("look")).status_code == 403
    assert _brand(client).status_code == 403


# ---- the logo


def _logo(color, kind="PNG"):
    out = io.BytesIO()
    Image.new("RGBA" if kind == "PNG" else "RGB", (300, 100), color).save(out, kind)
    return SimpleUploadedFile("logo.png", out.getvalue())


def test_a_logo_for_light_and_one_for_dark(client, people, settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    client.force_login(people["alex"])
    client.post(reverse("look"), {"light_logo": _logo((255, 0, 0, 128))})
    page = client.get("/").text
    light = siteconfig.get("light_logo")
    assert f'<img src="/site/{light}.png" alt="">' in page and "Powered by HoardStuff" in page
    assert 'data-theme="hoardstuff"' in page  # a logo alone leaves people their theme
    client.post(reverse("look"), {"dark_logo": _logo((0, 0, 255), "JPEG")})
    dark = siteconfig.get("dark_logo")
    page = client.get("/").text
    assert f'<source srcset="/site/{dark}.png" media="(prefers-color-scheme: dark)">' in page
    people["alex"].mode = "dark"
    people["alex"].save()
    assert f'<img src="/site/{dark}.png" alt="">' in client.get("/").text

    client.logout()
    for kind in branding.KINDS:
        answer = client.get(f"/site/{light}{kind}.png")
        assert answer.status_code == 200 and answer["Content-Type"] == "image/png"
        picture = Image.open(io.BytesIO(answer.getvalue()))
        assert picture.size == {"": (300, 100), "-app": (512, 512)}.get(kind, (180, 180))
        assert picture.mode == ("RGB" if kind in ("-touch", "-app") else "RGBA")  # what is see-through stays so
    assert client.get("/site/other.png").status_code == 404

    client.force_login(people["alex"])
    client.post(reverse("look"), {"light_logo_clear": "on"})
    assert client.get(f"/site/{light}.png").status_code == 404
    assert len(list(tmp_path.rglob("*.png"))) == len(branding.KINDS)
    client.post(reverse("look"), {"dark_logo_clear": "on"})
    assert not list(tmp_path.rglob("*.png")) and "Powered by HoardStuff" not in client.get("/").text


def test_the_mark_of_boardgamegeek_suits_light_and_dark(client, people):
    """Its terms ask for this mark, unchanged, on every site that uses its data."""
    client.force_login(people["alex"])
    plain, reversed_ = (f"/static/vendor/powered-by-bgg/powered-by-bgg-{kind}rgb.svg" for kind in ("", "reversed-"))
    for mode, there, not_there in (
        ("light", f'<img src="{plain}"', reversed_),
        ("dark", f'<img src="{reversed_}"', plain),
        ("auto", f'<source srcset="{reversed_}" media="(prefers-color-scheme: dark)"><img src="{plain}"', None),
    ):
        people["alex"].mode = mode
        people["alex"].save()
        page = client.get("/").text
        assert there in page and (not_there is None or not_there not in page)
        assert '<a target="_blank" class="bgg" href="https://boardgamegeek.com">' in page


@pytest.mark.parametrize(
    "raw", [b"<svg xmlns='http://www.w3.org/2000/svg'><script/></svg>", b"\x89PNG\r\n\x1a\nbroken"]
)
def test_a_logo_that_is_no_picture_is_refused(client, people, raw):
    client.force_login(people["alex"])
    page = client.post(reverse("look"), {"light_logo": SimpleUploadedFile("logo.svg", raw)})
    assert "a picture HoardStuff can use" in page.text and not siteconfig.get("light_logo")


def test_text_grows_with_the_size_that_someone_set_in_their_browser():
    """Sizes are in rem. Only letters that are part of a drawn cover, spine or place in a book keep theirs."""
    drawn = re.compile(r"\.(cover|spine|front|slot)\b|var\(--t\)")
    fixed = [
        line for line in CSS.splitlines() if re.search(r"font(-size)?:[^;}]*\dpx", line) and not drawn.search(line)
    ]
    assert not fixed and not re.search(r"@media[^{]*\dpx", CSS)
