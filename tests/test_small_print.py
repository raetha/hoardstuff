"""What the phone does with the small print of a card, and with a photo whose edges it can't see. The scripts run in
Node.js here, without a page or the text reader."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from django.conf import settings as conf
from PIL import Image, ImageDraw, ImageFilter

from hoardstuff import card_games

MAGIC = json.dumps(card_games.of("Magic: The Gathering").small_print.for_the_phone)
STATIC = Path(conf.BASE_DIR) / "hoardstuff/static"
pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="needs Node.js")

HALLS = [("a", "ltc", "361", 2023), ("b", "ltc", "391", 2023), ("c", "ltc", "391z", 2023), ("d", "ltr", "12", 2023)]
SNAKES = [("leg", "leg", "126", 1994), ("4ed", "4ed", "280", 1995), ("5ed", "5ed", "336", 1997)]
CHARIZARDS = [("base", "base1", "4/102", 1999), ("evo", "xy12", "11/108", 2016), ("plus", "xx", "4/99", 1999)]

OUTLAWS = [("own", "otj", "230", 2024), ("promo", "potj", "230p", 2024), ("other", "big", "12", 2024)]
LISTED = [("own", "usg", "245", 1998), ("list", "plst", "USG-245", 2021), ("later", "uma", "253", 2018)]


def run(script: str, *given, body: bytes = b"") -> object:
    ran = subprocess.run(["node", "-e", script, STATIC, *given], input=body, capture_output=True, check=True)
    return json.loads(ran.stdout)


@pytest.mark.parametrize(
    ("printings", "texts", "kept", "by"),
    [
        (HALLS, ["M 0361\nLTC * EN", "nothing"], "a", "number"),
        (HALLS, ["M 036)\nLTC", "M O361"], "a", "number"),
        (HALLS, ["M 0361", ""], None, None),  # one number alone can be a slip
        (HALLS, ["LTC", "LTC * EN"], "abc", "code"),
        (HALLS, ["LTC", ""], None, None),
        (HALLS, ["M 0777\nLTC", "M 0777\nLTC"], "abc", "code"),
        (SNAKES, ["© 1995 Wizards", "(c) 1995 Wizards of the"], ["4ed"], "year"),
        (SNAKES, ["© 1995 Wizards", "© 1996 Wizards"], None, None),
        (SNAKES, ["© 1993-1996 Wizards", "© 1996"], ["5ed"], "year"),  # it came out early the next year
        (SNAKES, ["1887 1995/2", "1887"], None, None),
        (CHARIZARDS, ["4/102", "4 / 102"], ["base"], "number"),
        (CHARIZARDS, ["11/108", "11/108"], ["evo"], "number"),
        # A promo and a copy in The List say what the card says that they are of.
        (OUTLAWS, ["U 0230\nOTJ * EN", "U 0230"], ["own", "promo"], "number"),
        (OUTLAWS, ["OTJ", "OTJ * EN"], ["own", "promo"], "code"),
        (LISTED, ["(c) 1998 Wizards", "1998 245/350"], ["own", "list"], "year"),
        (LISTED, ["245/350", "245/350"], ["own", "list"], "number"),
        (HALLS[:1], ["M 0361 LTC", "M 0361 LTC"], None, None),  # nothing to tell apart
    ],
)
def test_the_small_print_leaves_the_printings_that_fit(printings, texts, kept, by):
    script = """
      const [, at, texts, all, game] = process.argv;
      const printings = JSON.parse(all).map(([id, set, number, year]) => ({ id, set, number, year }));
      const { narrow } = require(at + "/small-print.js");
      console.log(JSON.stringify(narrow(JSON.parse(texts), printings, JSON.parse(game), 2027)));
    """
    left = run(script, json.dumps(texts), json.dumps(printings), MAGIC)
    assert left == (kept and {"kept": list(kept), "by": by})


@pytest.mark.parametrize(("mark", "foil"), [("star", True), ("dot", False), ("", None)])
def test_a_star_in_the_small_print_means_foil(mark, foil):
    fine = 20  # to a millimetre
    line = Image.new("RGB", (16 * fine, 68), "white")
    draw = ImageDraw.Draw(line)
    for left in (10, 34, 58, 134, 158):  # LTC, and then EN: only how large they are counts
        draw.rectangle((left, 20, left + 17, 41), outline="black", width=5)
    if mark == "star":
        draw.regular_polygon((104, 31, 10), 5, fill="black")
    elif mark == "dot":
        draw.ellipse((100, 27, 107, 34), fill="black")
    script = """
      const data = require("fs").readFileSync(0);
      const [, at, width, height] = process.argv;
      console.log(require(at + "/small-print.js").foil({ data, width: Number(width), height: Number(height) }));
    """
    assert run(script, *map(str, line.size), body=line.convert("RGBA").tobytes()) is foil


def test_one_digit_can_say_which_printing_it_is():
    script = """
      const edition = require(process.argv[1] + "/edition.js");
      const tiles = new Float32Array(edition.COLUMNS * edition.ROWS).fill(0.8);
      const printings = (...all) => all.map((digits, i) => ({ id: "p" + i, set: "ltc", alike: tiles, digits }));
      const numbers = new Float32Array(1);
      const given = [printings(0.95, 0.98, 0.94), printings(0.892, 0.895)];
      console.log(JSON.stringify(given.map((all) => edition.choose(all, numbers, null))));
    """
    clear, blurred = run(script)
    assert (clear["order"][0], clear["likeliest"], clear["by"]) == ("p1", 1, "print")
    assert blurred["order"][0] == "p1" and not blurred["likeliest"]  # first, but nothing is claimed


def card(seed: int) -> Image.Image:
    """Black all around, as many are, with enough on it to know it by."""
    one = Image.new("RGB", (315, 440), "black")
    draw = ImageDraw.Draw(one)
    for spot in range(90):
        left, top = 14 + (spot * 97 + seed * 41) % 270, 14 + (spot * 53 + seed * 67) % 390
        colour = tuple((spot * k * (seed + 3)) % 256 for k in (31, 57, 83))
        draw.rectangle((left, top, left + 8 + spot * seed % 19, top + 6 + spot % 17), fill=colour)
    return one


def test_a_card_whose_edges_do_not_show_is_known_by_its_picture():
    table = Image.new("RGB", (480, 620), "black")  # as black as the card
    table.paste(card(2), (80, 90))
    table = table.filter(ImageFilter.GaussianBlur(0.8))
    given = [table, card(2), card(5)]
    script = """
      const [, at, sizes] = process.argv;
      const edition = require(at + "/edition.js");
      const body = require("fs").readFileSync(0);
      let from = 0;
      const [seen, right, wrong] = JSON.parse(sizes).map(([width, height]) => {
        const data = body.subarray(from, (from += 4 * width * height));
        return { data, width, height };
      });
      const guess = [[95, 80], [392, 84], [388, 520], [92, 515]]; // up to three millimetres off
      console.log(JSON.stringify([right, wrong].map((scan) => edition.lineUp(seen, guess, scan))));
    """
    body = b"".join(one.convert("RGBA").tobytes() for one in given)
    right, wrong = run(script, json.dumps([one.size for one in given]), body=body)
    assert right["fits"] and not wrong["fits"] and right["fit"] > 2 * wrong["fit"]
    for (x, y), (across, down) in zip(right["corners"], [(80, 90), (395, 90), (395, 530), (80, 530)], strict=True):
        assert abs(x - across) < 1.5 and abs(y - down) < 1.5
