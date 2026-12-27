# Writing a plugin for a service

For a plugin that adds a feature, such as Decks, see the [guide in the marketplace](https://github.com/raetha/hoardstuff-marketplace/blob/dev/docs/feature-plugins.md).

A plugin connects HoardStuff to one other service. It can look things up there, say what things are worth, read a file that people take out of there, keep someone's account there in step, or several of these. The ones that come with HoardStuff are in [`hoardstuff/plugins/included`](../hoardstuff/plugins/included), and use nothing that yours can't.

This is new, and can still change until the first release. Plugins that look things up are asked whenever someone scans or searches, those that read files show on the import page, and those that fetch from an account under **Sync** on a collection.

## Adding one to your server

Put the plugin in a folder, mount that as `/plugins`, and restart:

```yaml
    volumes:
      - ./data:/data
      - ./plugins:/plugins:ro
```

`HOARDSTUFF_PLUGINS_DIR` names another folder. A plugin is a `.py` file, or a folder with an `__init__.py`. Names that start with `_` are skipped. If one can't be loaded, the container's log says why.

**A plugin can do anything HoardStuff can,** including reading everyone's collections. Only add ones you trust.

## Reading a file

```python
from hoardstuff.plugins import Plugin, Record, amount, day, filled, identifier, read_rows, whole


class Shelfie(Plugin):
    key = "shelfie"  # names it in the database, so never change it
    name = "Shelfie"
    about = "Your books, and what you paid."
    kinds = (
        "books",
    )  # any of books, screen, music, comics, boardgames, videogames, lego, cards, sportscards, coins, stamps, art, jewelry, barcode, none
    file_help = "In Shelfie: Settings, then Export."
    file_link = "https://shelfie.example/settings/export"  # if everyone gets it from the same page

    def recognises(self, file):
        # Pick headings that no other service has together.
        return file.has("Shelfie ID", "Book")

    def read_file(self, file):
        return read_rows(self.key, file, record_of)


def record_of(row, line):
    return Record(
        title=row["Book"],
        line=line,
        maker=row.get("Writer", ""),
        identifier=identifier(row.get("ISBN", "")) or "",
        data=filled(pages=whole(row.get("Pages", ""))),
        acquired_on=day(row.get("Bought", "")),
        price=amount(row.get("Paid", "")),
        source_id=row["Shelfie ID"],
    )
```

- `Record` is in [`record.py`](../hoardstuff/plugins/record.py). Fill in what the service has and leave out the rest. `data` takes the fields of the built-in type, by the keys in the type's [package](../hoardstuff/packages/included/collections/).
- `source_id` is the thing's number over there. It is how HoardStuff knows it the next time, so it has to stay the same.
- Set `kind` when one file has things for several kinds of collections, such as `"comics"` and `"books"`. Things of another kind than the collection start unticked.
- Set `owned` when the service says whether someone has a thing. Leave it at `None` when it only knows what they read or watched: people then tick what they own themselves.
- For box sets, `key` is a thing's number in the file, and `box` the `key` of the box it is in. The order doesn't matter.
- `file.table` has the rows of a CSV or tab-separated file. For XML, `file.root` is the name of the outermost element and `file.elements("Item")` gives each `Item` right below it. For a zip file, `file.names` lists what is in it and `file.inside(name)` unpacks one.
- Raise `BadFile` with a message for the person when a file can't be used.

## Keeping an account in step

```python
from hoardstuff.plugins import DeviceSignIn, Plugin, ask


class Shelfie(Plugin):
    ...
    signin = DeviceSignIn(
        "your-client-id",
        start="https://api.shelfie.example/oauth/device",
        token="https://api.shelfie.example/oauth/token",
        scope="library",
    )

    def check(self, account):
        return self._ask(account, "me")["name"]

    def pull(self, account):
        for book in self._ask(account, "books"):
            yield record_of_book(book)

    def push(self, account, record):
        ...
        return record.source_id

    def _ask(self, account, what):
        return ask(
            self.name, f"https://api.shelfie.example/{what}", headers={"Authorization": f"Bearer {account.secret}"}
        )
```

- **Signing in:** with `signin`, people get a short code to enter at the service, and HoardStuff looks after the tokens (OAuth 2.0 device authorization, RFC 8628). It works for a server at home, which the service can't reach. The client id isn't a secret; never put a client secret in a plugin. When a service has no such thing, set `key_help` and `key_link` instead and people enter a key. When that key takes a moment to make, add `key_page`, its page at the service, and `key_steps`, what to do there in a sentence. A service that gives a link with the code already in it (`verification_uri_complete`) is opened that way. For one that takes such a link without saying so, set `filled_in`. Ask for the password they use there only when a service gives its token for nothing else: fill in `log_in(key, username, password)`, which returns what to keep as `account.secret`. HoardStuff never keeps the password, so leave it out of that, and send it in the body (`form`), never in an address: see [`brickset.py`](../hoardstuff/plugins/included/brickset.py). For a service from before the standard, `DeviceSignIn` also takes `json=True`, `headers` and `code_name`, which is what it calls the device code when someone asks for the tokens: see [`trakt.py`](../hoardstuff/plugins/included/trakt.py).

- **OAuth 1.0a:** for a service that has only that, give `signin` a `SecretSignIn`. It needs a secret, which each server's owner enters for themselves. People come back to HoardStuff by themselves after they said yes, or bring a code when the service doesn't want this server's address. So make `signin` a property that reads it with `server_login` and gives `None` without one: see [`discogs.py`](../hoardstuff/plugins/included/discogs.py). `signed` makes the header for each request.
- **A key for everyone:** when one key can serve everyone who links their account, name the plugin that has it as its `lookup_key` in `server_key`. People then aren't asked for one, and until the server has it they hear whom to ask. In `log_in` the key is empty when the server's is meant: call `usable_key(key)` whenever you need it, and keep only what was entered, so that a new key for the server counts at once. Say in `own_key` why someone may still want their own, if there is a reason.
- **Folders:** when people sort their things into collections at the service, fill in `folders`, which gives `{number: name}`, and set `folder` on each record. People can then sync each folder with a collection of its own, and `push` gets the number in `record.folder`, or nothing for a collection that syncs with everything.
- `details_from` names the plugin that looks things up by the same numbers. What comes from an account is then filled in from exactly that thing.
- `check` says whose account it is, and `pull` gives everything on that person's lists. Leave out `push` when the service can't be written to.
- A series is one record with `show=True`. Put the seasons someone owns in `data["seasons"]`, as `["1", "2"]`, and something in `version` that differs once they watched more. `watched` then says how many episodes each season has and how many they saw. It is only called for series they have here. HoardStuff works out what that means for each set of discs, and `push` gets a set, also with `show=True`.
- `push` makes the service agree with one record, and must change nothing when it already does. It returns the record's `source_id` over there, or an empty text when the service doesn't know the thing.
- Say what the service is like when it differs from a list of someone's books: `sends = "owned"` when `push` only tells it that someone has a thing, and people can then never add everything on its lists; `sends = "both"` when it keeps a collection and also what someone made of the things in it; `whole_stars = True` when it rounds ratings, so that four and a half here isn't replaced by its four; `says_all = False` when something can be missing there because it has no room for it, such as being halfway, and not because someone took it out; `knows_owned = False` when it can't say what someone has; `every_read = False` when it only gives the last time something was read or watched.
- With `sends = "owned"`, `copy_of` can give a short text of what `push` says about someone's copy, such as its format. When that text changes, `push` gets the thing again.
- `record.ids` has the thing's numbers elsewhere, such as `{"tmdb": "603"}`, or `{"lego": "75192-1"}` for a set. Fill it in when the service gives them, since a number is a surer match than a title.
- `account.state` is a dictionary to remember things in between runs.
- `icon` shows beside your service's name, and on a collection that syncs with it: the `d` of one SVG path in a 24 by 24 box, drawn in black on white, or a tuple of several, each with its colour: `(("M0 0h24v24z", "#ba478f"), …)`. Without it, the first letter of the name shows. [Simple Icons](https://simpleicons.org) has many, free to use. Check that the service allows it, as [ours](integrations.md#icons) were.
- `reads` and `changes` tell people what HoardStuff reads in their account and what it changes there, before they link it. Mark both for translation if you can. People then choose to bring things in once, every hour, or both ways. The last is only offered with `push`, which is never called for the other two.
- People choose which of their collections sync. The plugin doesn't notice: it gives everything on someone's lists, and `push` gets only things from those collections.
- `ask` sends a POST when it gets `json` or `form`, and anything else with `method="PATCH"`.
- What you give is checked before HoardStuff uses it: a value of the wrong kind counts as missing, and a link that isn't http or https is left out. An account's list is read for 20 minutes, 300 MB and 100,000 things at most.
- Use `ask` for requests: it raises `SignInNeeded`, `Busy`, `Full` or `ServiceError`, which HoardStuff handles. `Full` is for an account that takes no more (it answers 420): the rest of that turn sends nothing, people see how many things didn't fit, and it is tried again an hour later. When the service has several limits, `room` says which one a thing counts for. Raise them yourself for what only you can tell.

- `ask` puts in the container's log which address answered with an error, and which one, without what was asked for or answered. When a service wants a token in the address itself, give that as `hide`, and it stays out of the log.

[`hardcover.py`](../hoardstuff/plugins/included/hardcover.py) is a full example.

## Looking things up

```python
from hoardstuff.plugins import Candidate, LookupKey, Plugin, fetch, read_json


class Shelfie(Plugin):
    key, name, kinds = "shelfie", "Shelfie", ("books",)
    about = "Old and rare books."
    rank = 30
    lookup_key = LookupKey("Books from before there were ISBNs.", "https://shelfie.example/keys")

    def search(self, words, kind, page=1):
        return [self._candidate(book) for book in self._ask("search", q=str(words), page=page).get("books", [])]

    def by_identifier(self, code, kind):
        return [self._candidate(book, exact=True) for book in self._ask("isbn", code=code).get("books", [])]

    def by_id(self, source_id, kind):
        book = self._ask(f"books/{source_id}")
        return self._candidate(book) if book else None

    def _ask(self, what, **params):
        headers = {"Authorization": f"Bearer {self.lookup_login()[1]}"}
        return read_json(self.name, fetch(self.name, f"https://api.shelfie.example/{what}", params, headers, pace=1))

    def _candidate(self, book, exact=False):
        return Candidate(
            title=book["title"],
            maker=book.get("writer", ""),
            year=book.get("year"),
            identifier=book.get("isbn", ""),
            data={"pages": book.get("pages"), "publisher": book.get("publisher", "")},
            cover_url=book.get("cover", ""),
            source=self.key,
            source_id=str(book["id"]),
            exact=exact,
        )
```

Every method is optional: fill in what the service can do.

- `search` gets the `Words` someone typed: `text` for anything, or `title`, `maker`, `publisher` and `year`. Give `PAGE` results at a time, best first.
- `by_identifier` gets a barcode or ISBN without spaces or dashes. Set `exact=True`, so that a single result can be added without asking.
- `amazon` in a `Candidate` or `Record` is Amazon's number (ASIN) for this very edition, if the service has it. Leave it out when it is only about the work.
- `in_shops` is for a service that only knows what shops call a thing. HoardStuff then looks for that name.
- `by_id` gives the same thing again, and keeps its details up to date.
- `by_ids` does that for several things at once. Fill it in when the service can be asked for them together. Otherwise `by_id` is asked for each.
- `look_alikes` is for cards found by their picture. It gives every printing that a photo can't tell from one for sure, in lists: those in one list look the same, and those in another differ a little, such as in the colour of the border. What to look for on the card itself is in the file of its game. `together` is how many cards `by_ids` gets with one request: with that, all printings that look alike are asked for, and not only the nearest ten. The phone then compares the card with the `cover_url` of each, so the site with those pictures has to let other pages read them (`Access-Control-Allow-Origin`). `set_of` gives the code of a card's set. `scan_of` gives the address of a small picture of a card, from its number, which side of it is meant, and what the list of cards has for it: the phone lays up to twenty of them beside the card to know which it is.
- `every_card` gives a `Listed` for each picture of each card there is, with what is `Printed` on it. `scripts/card_pictures.py` makes the list from it that the camera recognizes cards by, so this only does something for a plugin that comes with HoardStuff. `pictures_a_second` is how many of them the service lets one ask for.
- `enrich` adds what the service only gives for one thing at a time, once someone picked it.
- `has_editions` and `editions` are for a service whose search finds a work, and not the edition someone has.
- `whole_series` gets the name of a series, a few `things` that someone has of it as `Candidate`s, and the kind. Give a `WholeSeries` with a `Member` for everything in it, or `None`. Find the series through those things where you can, since a name can stand for several. Fill in `number` if the series has them, `date` as a year or a whole date, and `announced=True` for what isn't out and has no date. HoardStuff puts them in order and drops a list that has none of the things in it. `series_kinds` names the kinds you can do this for, if they aren't the same as `kinds`.
- `everything_of` is the same for what one maker made, such as the albums of an artist or the sets of a LEGO theme. It gets the maker's name. In both, `beside=True` is for what belongs there but shouldn't count, and `part` names a part of a large list, such as a subtheme. `beyond(number, printed)` says whether a card is numbered past the size of its set.
- `additions` gets a game as a `Candidate`, and gives a `WholeSeries` with a `Member` for every expansion or add-on that was made for it, or `None`. The game may come from another source, or be typed in: find it by its title and year then, and only when that is sure. Set `beside=True` for promos and what fans made: those show, but don't count as missing. For the other way round, fill in `extends` of an expansion's `Candidate` with the games it is for, each as `{"title": ..., "source_id": ...}`.
- **Comics:** `comics_in(text)` gives what "Batman (2016) #50" can mean, as a name, a number and the year the series began, likeliest first. Name a series with `series_name(name, began)` and an issue with `comic_title`, so that the same comic is called the same whichever source it comes from. A comic's barcode has 14 or 17 digits with the small one beside it.
- `spine` gets the `source_id` of something that was added, and says where a picture of its spine or the side of its box is: `Spine(url)`. When the spine is only the right edge of a larger picture, `edge` is how much of the width that is, in percent, and `whole` the width of that picture over its height. Asked by itself, some minutes later.
- `seasons` is for series on disc. Give the candidate `show=True`, and `seasons` returns the ones that came out, each with its year. Once someone picked a single one, its number stands after an `@` in the `source_id` that `enrich` and `by_id` get, as in `1438@2`.
- **Order:** plugins for the same kind are asked from the lowest `rank` to the highest, until one answers. The best source for each kind that comes with HoardStuff has 10, a second one 20, and Wikidata 90. Yours has 50 unless you say otherwise.
- **Sources of one card game** set `only = "Disney Lorcana"`, the name of the game, as in its file if it has one ([card-games.md](card-games.md)). `site` is the front page of the service, for the link at the bottom of each page. All of those are asked at once, and their results are mixed. Give the game as `maker`, the set as `series` and the number as `series_number`. `card_words(words)` tells a name from a number.
- `offered = True` shows a button to search your service too when another one answered. It is for a source that knows other things, not the same ones.
- `credit` is what stands beside your service's results when its terms want certain words, and links to `source_url`. `fetch` takes `keep`, in seconds, when a service doesn't let you keep answers for a day.
- `words.number` is a set's or a card's number.
- **Keys:** `LookupKey` takes what the key gets people, and the address of a page that says how to get one. The server has one for everyone, in `HOARDSTUFF_PLUGIN_SHELFIE_KEY`: your plugin's key in capitals, with `_` for each dash. `has_id=True` asks for a client id too, which is `HOARDSTUFF_PLUGIN_SHELFIE_ID`. With `personal=True`, for a service that wants everyone to use their own, each person enters one under Data sources instead. Without a key the plugin isn't asked, unless `needed=False`. A plugin can't have both a `lookup_key` and someone's account, so make two.
- `fetch` keeps answers for a day and leaves `pace` seconds between requests. It gives nothing for a page that isn't there, and raises `SourceError` when the service can't answer. Raise that yourself for what only you can tell.

[`musicbrainz.py`](../hoardstuff/plugins/included/musicbrainz.py) is a full example.

## Saying what things are worth

```python
from decimal import Decimal

from hoardstuff.plugins import LookupKey, Plugin, Thing, Worth, fetch, read_json


class Shelfie(Plugin):
    ...
    lookup_key = LookupKey("What your books are worth.", "https://shelfie.example/keys", personal=True)

    def worth(self, thing: Thing, currency: str) -> Worth | None:
        found = read_json(self.name, fetch(self.name, f"https://api.shelfie.example/prices/{thing.identifier}"))
        return Worth(Decimal(found["price"]), "EUR", "Used", found["page"]) if found else None
```

- `worth` gets a `Thing`: what is known about someone's copy, with its condition, the details in `data`, and the plugin and number it was looked up with (`source`, `source_id`). Say what **one** copy sells for, or `None` when you can't tell. No price is better than that of something else.
- For cards, `as_priced(thing)` says whether the usual price is that of this copy. It isn't for one that is graded, worn or in another language.
- Give the price in `currency` when the service has it. HoardStuff converts any other.
- `about` says which price it is, such as "Used" or "Foil". `url` leads to it.
- Return a `Decimal`, never a float.
- Many services allow only a subscriber's own use of their prices. Set `personal=True` on the key then: only a person can enter one, it is only used for that person's things, nobody else sees the prices, and they are deleted with the key.
- `price_days` says how old a price may get before the service is asked again. It is 7 unless you say otherwise. Fit it to what the service allows and how often its prices change. A number under Data sources goes before it.
- A service that takes many things in one request: set `prices_together` to how many, and write `worths(things, currency)`, which gives a `Worth` or `None` for each, in the same order. It also needs `prices_own = True`, which says that it only knows what was looked up with it. [`scryfall.py`](../hoardstuff/plugins/included/scryfall.py) does this. `worth` is still used for a single thing. Give `fetch` `keep=0` in `worths`, so that the next round gets new prices.
- `price_page(thing, currency)` gives the address where people can see today's price themselves. Work it out without asking the service, since it is also shown to people without a key. The `url` of a `Worth` goes before it. For cards of a game whose file has `tcgplayer`, it is a search there unless you write one.
- When there is no new price, the last one stays with its date, unless the thing changed.
- A thing is asked about when it is added, when it was changed, and when its price is that old. Those with the oldest price come first. After a 429, the service is left alone for six hours.

[`pricecharting.py`](../hoardstuff/plugins/included/pricecharting.py) is a full example.

## Versions

`API` in `hoardstuff.plugins` goes up when existing plugins would stop working. Set `api = 1` in your class to say what yours was written for: a server with another version leaves it out and says so in its log.
