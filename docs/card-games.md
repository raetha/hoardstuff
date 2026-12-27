# Adding a card game

People can keep cards of any game: they type the name of the game themselves. A game that HoardStuff knows more about has a package of its own, and usually a plugin that looks its cards up:

| What | What it says | Without it |
| --- | --- | --- |
| `collections/lorcana/collection.json` in the [marketplace](https://github.com/raetha/hoardstuff-marketplace) | The game: its finishes, types of deck, kinds of cards, and how to read a card | Cards can be kept, with no help that is made for the game |
| `hoardstuff/plugins/included/lorcast.py` here | The service with its cards: searching, prices, and the pictures that the camera compares with | Cards are filled in by hand |

A game can have the first without the second. Two games can't share a plugin, but one game can have several.

## The package

```json
{
  "format": 1,
  "package": "lorcana",
  "version": "1.0.0",
  "name": "Disney Lorcana",
  "about": "Cards with their sets, ink and types of deck.",
  "of": "card-games",
  "is": {"maker": ["Disney Lorcana", "Lorcana"]},
  "choices": {"finish": {"options": {"Regular": "", "Cold foil": "Cold foil shines all over."}}},
  "plugins": {
    "decks": {
      "types": {"core": {"name": "Core Constructed", "size": 60}},
      "kinds": [{"word": "character", "name": "Characters"}, {"word": "action", "name": "Actions"}]
    }
  }
}
```

[The one of Magic](../hoardstuff/packages/included/collections/magic/collection.json) uses nearly everything there is. How it gets here is in [development.md](development.md), "The built-in types and themes". `hoardstuff/card_games/base.py` says what each part means.

- **`is`** has what every card of the game says as its game, which never changes, and then what else people call it. Capitals, accents and spaces never matter.
- **`choices`** has the finishes, each with how to see that a card has it, if it is hard to tell. All games together make the choices of a card's Finish, and a card is only asked those of its own game. Cards store the word, so never rename one. Use a word that is there already when it means the same.
- **`fields`** adds details that only this game has.
- **`types`** of deck are stored by their key, so never rename that. With `exactly`, a deck has just as many cards, and otherwise it can have more.
- **`kinds`** are found in what a card says it is (`data["kind"]`), the first word that fits.
- **`look_alikes`**, under `card-scanning`, are sets whose cards don't say which set they are from, each with how to know it.
- **`small_print`** says how to read the bottom of a card while scanning. Numbers such as `0361` and `4/102`, the letters of a set and a year are read for every game. It adds what only this game has, such as a star on foils.
- **`services`** has what TCGplayer calls the game in its addresses. With it, every card links to a search there for today's price.
- **`statistics`** adds charts to the page of a type with several games.

## The plugin

[plugins.md](plugins.md) is the guide. For cards:

- `only` is the first name in `is`, which connects the two. Inside the plugin, `self.game` is what the package says. `site` is the front page of the service, which HoardStuff links to at the bottom of each page.
- `search`, `by_id` and `whole_series` find cards and list a set. Give `finishes` in the words of the package. `worth` gives prices.
- `every_card` lists the small picture of each card, and the camera then recognizes the game. `scan_of` gives the address of such a picture for the phone, if the service lets other sites read them.
- [`tcgdex.py`](../hoardstuff/plugins/included/tcgdex.py) is a good one to start from: one search, one card, one set.

Before you write it, read what the service allows and put that in [integrations.md](integrations.md), "Card games".

## After that

1. Add answers of the service to `tests/test_lego_and_cards.py`, cut down to what is read, and a question to `scripts/check_sources.py`, which asks the real service.
2. Name the game in the guide where it lists them: `docs/guide/types.md`, `lookups.md`, `values.md`, `adding.md` and `privacy.md`.
3. Once it is on `dev`, start the workflow "Card pictures" by hand, or wait up to a week. Until then the camera doesn't know the new cards.

## When a game brings something new

- **A detail that no other game has** goes in the `fields` of its package. Things keep their details as JSON, so that takes no migration. Look first whether one that is there fits, such as "Kind of card".
- **Something that all cards could have, or that has to be searched or counted quickly**, may need a column or a table. Then add a migration ([development.md](development.md), "Migrations").
- **Another way to read a card**, such as a code like `OP01-001`, or cards of another size than 63 by 88 mm, needs work in `small-print.js` of the plugin Card scanning and `edition.js`. Put what differs in `SmallPrint`, so that the scripts never ask which game it is.
