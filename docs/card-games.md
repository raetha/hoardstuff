# Adding a card game

People can keep cards of any game: they type the name of the game themselves. A game that HoardStuff knows more about has a file of its own in `hoardstuff/card_games`, and usually a plugin that looks its cards up. Nothing else lists the games, so adding one takes two files:

| File | What it says | Without it |
| --- | --- | --- |
| `hoardstuff/card_games/lorcana.py` | The game: its finishes, types of deck, kinds of cards, and how to read a card | Cards can be kept, with no help that is made for the game |
| `hoardstuff/plugins/included/lorcast.py` | The service with its cards: searching, prices, and the pictures that the camera compares with | Cards are filled in by hand |

A game can have the first without the second. Two games can't share a plugin, but one game can have several.

## The game

```python
from django.utils.translation import gettext_lazy as _
from django.utils.translation import gettext_noop

from .base import REGULAR, CardGame, DeckType

GAME = CardGame(
    # Names that are the same in every language.
    # not shown from here
    name="Disney Lorcana",
    also=("Lorcana",),
    # shown again
    finishes={REGULAR: "", gettext_noop("Cold foil"): _("Cold foil shines all over.")},
    deck_types={"core": DeckType("Core Constructed", 60)},
    kinds=(
        ("character", _("Characters")),
        ("action", _("Actions")),
        ("item", _("Items")),
        ("location", _("Locations")),
    ),
)
```

The file is found by itself. `hoardstuff/card_games/base.py` says what each part means, and only `name` is needed. [`magic.py`](../hoardstuff/card_games/magic.py) uses nearly all of them.

- **`name`** is what every card of the game says as its game, so it never changes. `also` has what else people call it.
- **`finishes`** become choices of a card's Finish, for all games together. Cards store the word, so never rename one. Use a word that is there already when it means the same.
- **`deck_types`** are stored by their key, so never rename that.
- **`kinds`** are found in what a card says it is (`data["kind"]`), the first word that fits.
- **`look_alikes`** are sets whose cards don't say which set they are from, each with how to know it.
- **`small_print`** says how to read the bottom of a card while scanning. Numbers such as `0361` and `4/102`, the letters of a set and a year are read for every game. It adds what only this game has, such as a star on foils.
- **`tcgplayer`** is what TCGplayer calls the game in its addresses. With it, every card links to a search there for today's price.

## The plugin

[plugins.md](plugins.md) is the guide. For cards:

- `only` is the game's `name`, which connects the two. Inside the plugin, `self.game` is what its file says. `site` is the front page of the service, which HoardStuff links to at the bottom of each page.
- `search`, `by_id` and `whole_series` find cards and list a set. Give `finishes` in the words of the game's file. `worth` gives prices.
- `every_card` lists the small picture of each card, and the camera then recognizes the game. `scan_of` gives the address of such a picture for the phone, if the service lets other sites read them.
- [`tcgdex.py`](../hoardstuff/plugins/included/tcgdex.py) is a good one to start from: one search, one card, one set.

Before you write it, read what the service allows and put that in [integrations.md](integrations.md), "Card games".

## After that

1. Add answers of the service to `tests/test_lego_and_cards.py`, cut down to what is read, and a question to `scripts/check_sources.py`, which asks the real service.
2. Name the game in the guide where it lists them: `docs/guide/types.md`, `lookups.md`, `values.md`, `adding.md` and `privacy.md`.
3. Once it is on `dev`, start the workflow "Card pictures" by hand, or wait up to a week. Until then the camera doesn't know the new cards.

## When a game brings something new

- **A detail that no other game has** goes in the fields of the [package](https://github.com/raetha/hoardstuff-marketplace) `card-games`. Things keep their details as JSON, so that takes no migration. Look first whether one that is there fits, such as "Kind of card".
- **Something that all cards could have, or that has to be searched or counted quickly**, may need a column or a table. Then add a migration ([development.md](development.md), "Migrations").
- **Another way to read a card**, such as a code like `OP01-001`, or cards of another size than 63 by 88 mm, needs work in `static/small-print.js` and `static/edition.js`. Put what differs in `SmallPrint`, so that the scripts never ask which game it is.
