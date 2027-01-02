# Architecture

What HoardStuff is built from, and why. Aim: easy to run at home today, without closing the way to a large public site (hoardstuff.com) later.

## Choices

| Choice | Why | What it costs |
| --- | --- | --- |
| **Django**, server-rendered pages | Accounts, permissions, migrations, and SQLite, PostgreSQL and MariaDB from one set of models, all long-lived and well known | Highly interactive screens need more hand-written JavaScript |
| **No front-end build** | One stylesheet and a few small scripts. Nothing to compile, and pages stay fast on old phones | No component library |
| **SQLite by default** | A household needs nothing else, and it is the quickest of the three here. Write-ahead logging lets people read while someone saves | One server only, so a public site uses PostgreSQL. See "Which database" |
| **Redis or Valkey optional** | One worker keeps wrong-password counts, lookup answers and request pacing in memory. Several workers need to share them, whichever database is used. It speeds up no page | Without it, those are forgotten on restart. With it, pages fail while it is down |
| **PyMySQL** for MariaDB | Pure Python, so the image needs no compiler and arm64 builds are quick | Django only officially supports mysqlclient, so CI runs every test on MariaDB |
| **Type fields as JSON** on each item | Built-in and home-made types work the same, without a migration per type | The database can't check them; the form does |

## Where things are in the code

Each part of HoardStuff is a Django app with its own tables, such as `lending`, `lists` or `wishes`. `inventory` holds collections and things, and the others build on it. `plugins` has the services: a file there is all that a new source or tracker needs.

A page is a view in a file named after its task: `inventory/shelf_views.py` is the page of a collection, `adding_views.py` everything between "Add" and a new thing. A view reads what was asked, calls other modules for the work, and picks a template. What more than one page needs isn't in a view:

- `inventory/access.py` opens collections and things for a person, and says what they may do. Every page starts there.
- `inventory/finding.py` is a search, for whichever page needs one: search itself, lists, changing several things, "Pick one".
- `inventory/looking_up.py` asks the sources, for adding a thing and for a wish. `inventory/arrivals.py` saves what they found.
- `actions.py` in an app has what people can do there, one function for each thing. A page calls it, and so does the API. See "What people do".
- `api/` has the same things for other programs. See "The API".
- `public_links.py` has the links that anyone can open, for collections, lists and wish lists alike.
- `inventory/sections.py` divides a collection, such as cards by their game.
- `inventory/additions.py` knows which things go with another one, such as expansions with their game.
- `packages/` reads and checks types that come as packages, and has a copy of ours. See "Types, themes and plugins as packages".
- `inventory/features.py` names what HoardStuff can do for a type, such as decks or a page of what is missing. A type's package says which it has, and no code asks which type something is.
- `inventory/looks.py` says how big a thing is drawn, whether it shows a spine or its front, and what the views are called. `inventory/machines.py` has the marks of consoles and computers.
- `card_games/` makes what the package of each card game says into one object, with everything that differs between them: finishes, types of deck, kinds of cards, how to read one. No other code asks which game a card is from ([card-games.md](https://github.com/raetha/hoardstuff-marketplace/blob/dev/docs/card-games.md)).
- `extras/` has the features that are part of HoardStuff and can be turned off: loans, wish lists and lists. See "Features that can be off".
- `inventory/history.py` keeps what people did, and `inventory/undoing.py` takes it back.
- `asked.py` reads what a request says: which page, which row, where to go next.

### What people do

Something that a person does can come from a page or from a program. So it is a function in the `actions.py` of its app, which gets the person, the number of what they mean, and what they want. It checks what they may do, does it so that it can be undone, starts what follows, such as asking for a price, and gives back a `Did` with what to tell them. It raises `Refused` when it can't be done like that. `hoardstuff/actions.py` has both.

- A page reads the request, calls the action, and says what came of it: a message, and where to go next. It changes nothing by itself.
- What someone filled in is read by a form, for a page and for a program. A program sends only some fields, so a form takes `only`, and has just those. What can be put in a field is then said once.
- An action gets the form as a function that makes it, and calls that once the thing is held. So a form always lies beside what others saved until then.

Everything that someone does with things, collections, places, types of their own, loans, lists and wish lists works like this. What goes with what, files, codes, and changing several things at once are in files of their own in `inventory/`, each named `*_actions.py`. Not here, and only on the pages, are accounts, groups, who something is shared with, links that anyone can open, and the server's settings, since no program may change those. Bringing in a file and linking a service are only there too, since someone has to look and choose on the way.

## Data

- A **collection type** says what its things are called, their shape on the shelf, which sources to ask (none, for home-made types unless their maker says otherwise), and its own fields. The built-in ones are packages, and are copied into the database after each migration (`inventory/builtin_types.py`).
- `CollectionType.offered` says whether new collections can be of a type. Administrators set it for the whole server, and whoever made a type can use it either way (`inventory/collecting.py`). It never touches collections that exist. There is no choice per person: a type someone has no collection of only shows where a collection or a wish is started.
- A **personal type** holds the fields one person added to a type for themselves.
- **Added fields** belong to the collection's owner and show for everyone it is shared with. Their keys start with `my-`, which a type's own keys never do, so a lookup can't fill them and an update to a built-in type can't clash with them.
- A **collection** has one type, one owner and a wall colour. A **membership** shares it with one person or one group. See "Who can do what".
- An **item** is one edition of a thing: a hardcover and a paperback of The Hobbit are two, each with its own ISBN. It has the columns everything shares and `data` for its collection's fields. Copies that differ in price, condition or signature are items of their own; `copies` counts the ones that don't, and `price` is what all of them cost together. See "The same thing more than once". `search_text`, `sort_title` and `series_key` are worked out on save, so searching and sorting behave the same on every database.
- An item can name an `owner`, who a request to borrow it goes to. `belongs_to` works out whose it is: with no owner, a `joint` collection's thing is everyone's, and any other's is the collection's owner's. Someone who loses access keeps their name on their things.
- A **work** isn't kept anywhere: things of one type with the same `work_key`, made from the plain title and first maker, are editions of one. It is worked out on save too. `same_as` holds what someone said instead, to join a translation or part two that only share a name. Ebooks and audiobooks are formats of a book rather than types of their own, so one search, one count and one page cover every way someone owns it, and the lookups are the same. A type's field can be marked `work` (the same for every edition, copied when adding another) or `only` (for some formats).
- A **series** is what a source calls a series, a franchise or, for films, a "collection": all the Ghostbusters films, or Discworld. Here a collection is always what someone owns. `series_key` makes "The Broken Earth" and "Broken Earth" one series.
- A **picture** belongs to one item, which names the one shown as its cover. Each is kept in three sizes, the largest 2000 pixels, and re-encoded, which also drops the place a phone wrote into a photo.
- A **spine** is a picture on the item itself (`spine`, `spine_ratio`), cut out of one of its pictures or fetched, and kept in one size. Only `inventory/spines.py` writes it. `spine_own` says that someone chose it, or chose to have none, so the source leaves it alone.

### Photos of spines

Someone who photographs a spine holds the phone at an angle, with a table or other spines around it. `inventory/edges.py` finds the four corners, and `spines.straighten` makes it look as if seen from the front.

- **No model that learned from pictures, and no other service.** A spine has four straight sides, which can be looked for directly. That takes numpy, no download, and about 0.4 seconds on one core of a server. Models that cut things out are tens to hundreds of megabytes, and give a shape with soft edges, not corners.
- **How it looks:** the clearest straight lines in a small copy of the photo, then every pair of them that could be the two long sides, with the best place for each end. Each guess is judged by how clear its sides and ends are, its size, and how near the middle it is. It loses when its sides go on past its ends, since it is then only a part, and when a clear line runs all along inside it, since it is then two things in a row. The corners are then put right on a sharper copy.
- **How often it is right:** tried on 137 frames of phone videos of books and cereal boxes from Google's Objectron set, with half of them kept apart until the numbers above were chosen. On that half the first guess was right in 57 of 68, judged by eye, and one of the three in about 61. In 60 made-up rows of seven, put together from the same spines, the first was right in 68% and one of the three in 88%. The pictures aren't in the repository. No photos that people took for this were tried yet.
- **So it is a guess, and shown as one.** Nothing is kept until someone has seen it, and there are two more places to try. Without JavaScript, those are links, and the corners are numbers.
- The page draws its preview with the same steps in `app.js`. Change both together.
- A picture that is long and narrow already was cut out before, and is taken whole.

### Photos of art

`inventory/artwork.py` looks for the image and its frame with the same lines, for another shape (`edges.PAINTING`). A frame is a second outline around the first that is about as wide on every side.

- **Inside a painting are lines too,** and many photos are of nothing but the painting. So a guess only counts when it is clear and large enough (`SURE`). Otherwise the outline is the whole photo. Tried in December 2026 on some 100 pictures of paintings, drawings and walls from Open Images, by eye: every piece on a wall with clear edges was found but a few, and in about one of 15 pictures without any edges it saw some.
- **Both are ordinary pictures of the thing,** and `Picture.cut` says which is which. Keywords come from the image alone while it is there (`keeping.telling`). The photo is dropped, which can be undone for 30 days.
- **Nothing is kept until someone has seen it,** as with spines. That page comes by itself after a photo is added, until the thing has its image: later ones are of the back or the signature.

## Files

`hoardstuff/files` keeps receipts, rules, warranties and other papers with a thing. The content is in the data folder, beside the pictures, and what is known about it is in the database: `StoredFile` for the content, `Attachment` for a thing having it.

Keeping the content in the database was the other option. Then one copy of the database is a whole backup, and a file can't be lost apart from its row. Measured on SQLite with 300 files of 3 MB beside 10,000 things:

| | In the database | In the data folder |
| --- | --- | --- |
| Size of the database | 921 MB | 21 MB |
| Copy the database while it runs | 1.7 seconds | 0.05 seconds |
| Add one file | 10 ms | 1 ms |
| Longest that someone else's change waits for a 50 MB file | 79 ms | 2 ms |

- **Backups decide it.** A file never changes once it is kept, so a backup tool that skips what it has copies only new ones. A SQLite database that holds them changes as a whole. Deleting files doesn't make it smaller either, until it is rebuilt.
- **Moving is no harder.** The data folder has to come along anyway, for pictures and the secret key. `copy_database` moves the rows between any two databases, and says how many files aren't in the folder.
- **Memory:** Django reads a value from the database whole. A file is sent piece by piece.
- **A large site** keeps files in object storage such as S3. All reading and writing goes through Django's `default_storage`, so that is a setting and a library, not a redesign.
- **What it costs:** the database and the folder can differ. Content is written before its row and deleted after it, so what a crash can leave is content that nothing uses. Nothing sweeps that up by itself: a server started with the wrong or an older database would then delete everybody's files. A backup copies the database first and the folder after it, for the same reason.

How it works:

- The same content from one person is kept once, and any number of things can have it: one receipt for five games. It goes when the last of them lets go (`keeping.let_go`), however that thing was deleted. Two people never share one, so nobody can find out that someone else has a file.
- A file is for those whom `private.knows` names, like the price, until someone who may change the thing shows it to everyone who sees that in its collection. `keeping.seen_by` has the rule. Public pages and lists never show files, also because rules usually have a copyright.
- `reading.py` decides what may be kept, by its content: PDF, pictures, text, and Word, Excel and OpenDocument files without macros. No HTML or SVG, which could run scripts as this site. A picture is written anew, without the place where it was taken. Only PDF, pictures and text open in the browser, under a page policy that allows nothing. The rest is downloaded.
- What someone added counts towards their room (`files_mb`), 1000 MB unless the server's owner says otherwise.

## The same thing more than once

Two people who share collections can both have Dune, and one person can have it twice. Each of those is an item, and nothing ties them together in the database: `inventory/copies.py` works out which items are copies of one edition when a page asks, among the things that person may see. A table of editions that items point to was the other option. It would let one person's correction change someone else's thing, and tell people that a copy they can't see exists.

- `copies.same` goes by ISBN first, then by the source's number, then by barcode. A source's number outranks a barcode because everything in one box can carry the same one. Without any of those, it is the same work with nothing that tells the two apart, such as another format, publisher or year, or for art another size. When in doubt, they are shown as editions.
- A count is enough while nothing differs. "One more" raises it, and `copies.set_apart` takes one out again as an item of its own, with its share of the price. `copies.join` puts two back into one count. It only does that when nothing would be lost: what someone noted differently is named, and both stay.
- A new copy started from someone else's item takes what the thing is, never what was noted about their copy or fields they marked private.
- While adding, `copies.find` tells a person's own copy in this collection from the copies of others and those in other collections. Only the first stops a scanned stack from being added by itself.
- When a list says someone has a thing, only their own copy or everyone's answers for it (`Known` in `importing/saving.py`). A list that only says what they read can be about a friend's copy.
- The search filter "Had more than once" compares everything someone can see, whatever they search for. Statistics leave it out, since they may count fewer things than that.

### The copies of a card

Of a card people care about each copy: its corners, its finish, its grade. They also have 200 Forests, and care about none. So a copy that has something of its own is an item, and all others are one item with a count, as with everything else. What is new is only how they are shown: together.

- **No table of copies.** Records below the card's own were the other option. Each would need its own owner, tags, place, loans, price, files, history and place in an export, which are all things an item has already. Nothing had to learn about a second kind of thing.
- `Item.card_key` says which printing a card is: the source's number, or for one typed by hand its name, set, number, year and parallel. It is worked out on save and has an index, so that a binder of thousands can be put in piles by the database. Finish, language, grade and condition are about the copy and aren't in it. A printing is: its price, number and picture differ. A card that says neither its source nor its number has no key, and stands alone.
- `copies.piles` leaves one tile for each card and person, with the sum on it. Two people's copies stay two tiles. The list and the editions show each copy, for what sets it apart, and so does a public page, whose card pages don't list the others.
- **A photo of someone's own copy** is a `Picture` without a `source_url` (`copies.own_photos`). It never takes the place of the published picture. Only the card itself is kept: `static/card-photo.js` finds it, by lining it up with the published picture where there is one, and otherwise by its edges. `inventory/cropping.py` cuts it out, as for spines. Without JavaScript the server looks for the edges, and keeps the whole photo when it finds none.
- Nothing is counted with a copy that has a photo, since nobody could then tell which one it shows. While scanning, the photographed one becomes an item and the rest are counted with those that have none.
- **Where they are** (`inventory/whereabouts.py`): an item is in one place, with all its copies. So Forests in two boxes are two items with a count each, not 200. `move` makes and fills those: it counts copies with the ones that are there already (`copies.alike`), so that moving cards about doesn't leave a trail of items. Nobody is asked then, so what only one of them says sets them apart too: a foil isn't counted with those that don't say. Scanning into a box goes the same way. The rows add up to all copies on the page. A card in a deck is there and not also in its box, so each row of places only counts the copies that are in no deck, and only those can be moved.

## What is missing from a series

`inventory/series.py` lays what someone has beside what a source lists. The list is kept (`Series`), and which things are had is worked out when a page asks, among the things that person may see.

- **Each collection keeps its own lists.** One for the whole server would save some requests, but two series can have one name, keys belong to people, and what someone leaves out is up to them.
- `lookup.whole_series` asks the plugins in order of their rank. A list counts only if at least one of the person's things is in it. That is what keeps out another series of the same name.
- `WholeSeries.matches` goes by the source's own number, then the title, and then the number in the series, for translations. A title is enough when the thing says it is in the series. Otherwise the maker has to agree, or for a film the year, because many titles are used twice.
- **Cards, comics and LEGO go by number** (`lookup.NUMBERED`), since many of them share a title. A title only counts for one without a number, when nothing else in the list is called that.
- **A LEGO theme and an artist's albums go by maker**, so a list has a `by`: nothing for a series, `maker` for these. A plugin gives them with `everything_of`. MusicBrainz counts an album once and we have its releases, so albums are matched by title.
- **Quiet kinds** (`quiet` in `inventory/features.py`: LEGO, cards, comics) say nothing about what is missing until someone asks: no gaps in the Series view or on a thing's page, only a link. Nor does an artist's page of albums. Their lists are only fetched when someone chooses one on the page What's missing, and are then kept fresh like the others. This was asked for: few people want a whole set, and being told about hundreds of missing cards each time is no fun.
- Where most things in a list have a number, the ones without are companions and maps. They are shown, but not counted.
- Without a list, the numbers of the things that are there tell the gaps. That works for every type, also ones people make. A set of cards has to be half full first, or a few cards would bring hundreds of gaps. Numbers never say that a series is complete, since nobody knows what the last one is.
- What someone has in another collection of their own counts as had. A friend's copy doesn't, but is named. For someone who only looks at a collection, only what is in it counts.
- A filter or search in the Series view hides the gaps, since what it hides isn't missing. The public page never has them.

### Coin books and stamp books

Coins have no source that lets us keep its list (`docs/integrations.md`, "Coin and stamp lists"), so the books are our own. They are a plugin, `coin-books`, in the marketplace's repository, and how they work is in its [docs/coin-books.md](https://github.com/raetha/hoardstuff-marketplace/blob/dev/docs/coin-books.md). Stamp books are another, `stamp-books`, so that a server can have either without the other. They were one at first: a migration and `importing/restoring.py` give stamp books from then to the new one. A type has them when its package names the plugin.

What fills a place is worked out when a page asks, from what each coin or stamp says it is. For that the plugin goes over every one that a person can see: `Here.alike` in `plugins/here.py` keeps what it makes of each in memory until something changes, for each collection by itself and never for a person, since what they may see differs.

The choices above a collection (`inventory/narrowing.py`) come from fields with `pick`, and the year for coins and stamps. A field that is private never is one.

## Box sets and seasons

What is in a box is an item of its own that points to the box (`Item.box`), one level deep. A list of titles in the box's `data` would have been less work, but then a film in it could have no rating, cover, list or place in its series.

- Whose it is, where it is, its collection and the number of copies are the box's: `Item.FOLLOWS`. Saving a box copies them to what is in it, and saving something in a box takes them from it, so every rule about access and places works without knowing about boxes. A bulk `.update()` of one of these columns has to include what is inside (`Q(pk__in=...) | Q(box__in=...)`).
- Pages that show a shelf as it stands ask for `box=None`. Search, statistics, series and editions look at everything, since they are about what someone has rather than what stands there. Price is on the box, or on each thing in it for who knows it, and never worked out from the other.
- What is in the bin stays as it is while its box moves, and only follows again once it is put back or its removal is undone. So a thing and the box it names can be in two collections: give each its own (`undoing.open_things`), never one the other's. A box that seems to be where the thing was leaves the two apart, or moves back when it is saved.
- All changes to what is in a box go through `inventory/boxes.py`. Removing a box and bringing it back is in `inventory/removing.py`: what is in it goes to the bin at the very same time as the box, which tells it from what was removed before.
- Lending a box lends what is in it (`lending.loans.out`), while a box that lacks one thing is still at home.

A series on disc is one item for each set someone bought, with the numbers of its seasons in `data`. An item for each season would have made "The Complete Series" a box with nothing worth saying in it. `inventory/seasons.py` works out what is missing over all sets of the same work with the same owner, when a page asks. The seasons in a set are what its owner has, so a refresh never changes them. It does change how many there are.

## Decks

A deck is a bundle ([What plugins keep](#what-plugins-keep)) that belongs to one collection of cards and to who made it, and an `Inside` says how many copies of a card are in which part of it. It isn't a place: a card in a deck still has the place it goes back to, and a deck has a commander, colors and a type, which a box doesn't. It isn't a list either, since a copy can be in one deck only.

- **The numbers in the rows can be too high, and that is on purpose.** Someone can sell a card or lower its count anywhere. `bundles/keeping.py` takes each row for as many copies as there are, the oldest rows first, so nothing has to be put right then, and undoing it brings the deck back too. Everything asks there, and never reads `Inside` by itself. `keeping.put` first writes the real numbers down, or an old row would take back later what is put in another deck now.
- A card that is binned, sold or moved to another collection is out of the deck, but its row stays (`Inside.objects.here()`), for the same reason.
- `keeping.put` takes copies of the one item it gets. `put_any` also takes those that are just as good but kept elsewhere (`copies.any_of`), the ones without a place first. The deck can then have two rows of Forests, since they go back to two boxes.
- When some copies are set apart, those in decks stay with the pile, as long as it has enough. Copies counted together add up. `inventory/copies.py` calls `split` and `take_over` for that.
- Who sees the collection sees its decks, but not where a deck is: `Places.tell` works for a deck as for a thing. Changing one takes `bundles.keeping.can_change`, and changing which cards are in it also takes the right to change each card. Nothing about decks is on a public page.
- The deck someone fills while scanning is remembered in their session, and every form on that page names it. So a card never goes in a deck that the page didn't show, for example after another tab chose another one.
- Colors are Scryfall's `color_identity`: also those in the text of a card, since that decides which decks it can be in with a commander. They are shown as dots of our own beside the words, not with the game's signs.

**The pages** are the plugin's, in the marketplace's `features/decks/`. **What a game has** is in its package, under `plugins`, `decks`: its types of deck with their usual size, the parts of a deck, the kinds of cards and its colors (the marketplace's [docs/card-games.md](https://github.com/raetha/hoardstuff-marketplace/blob/dev/docs/card-games.md)). A deck stores the key of its type, so rules can be added beside each type later without touching a deck. A custom one has the key `custom` and a name.

## What plugins keep

Everything that a plugin stores is in two tables, whichever plugin it is. A `Bundle` is one thing of its own, such as a deck or a coin book: its collection, name, owner and place, and what only the plugin understands in `data`. An `Inside` says which things are in it, how many copies, and in which part.

- **Why not tables of a plugin's own:** backups, exports, deleting an account and moving to another database then cover its data without knowing it, also while the plugin isn't there. A plugin can't leave a table behind, or break the database with a migration.
- **What may be in `data`** is said by its kind (`bundles/kinds.py`), and `Kind.clean` goes over it each time it is written. The same goes for one that comes out of an export, which someone may have altered.
- **A bundle belongs to one person, or to nobody.** Who may change it follows from that: its owner, or whoever manages the collection.
- **Whether the things in it are really there** is up to the kind too (`holds`). A card in a deck isn't in its box, so everything that says where things are counts it there, without knowing what a deck is.
- The names of a plugin and of a kind are stored, so they are never changed.

What a plugin finds out elsewhere by itself is kept apart, in `Learned`: about a name, such as when a writer was born, and for as many days as its `plugin.json` says.

- **It is about nobody here.** It has no collection and no person, so it is in backups but in no export, and deleting an account leaves it. Half the time before it runs out it is asked for again, and a job clears what ran out, also of a plugin that is gone.
- **It is never listed.** The names together tell what people on the server have. So a page has to ask about names that it has already (`Around.learned`), and only a job can go over them all. Everything goes through `bundles/learning.py`.
- **Finding nothing is noted too,** or the same unknown names would be asked about every time.

## Plugins with features

A plugin that adds a feature, such as Decks, is a folder in the marketplace's `features/`: a `plugin.json` with what it asks for and keeps, its code, and its pages. A type's package names the plugins it is for. Services are packages with code too: see "Other services".

- **One interface** (`plugins/features.py`). A plugin imports from there and from a short list of harmless parts of Python. It gets a `Here`, which stands for one person looking at one collection, and through it stand-ins for things and for what it keeps (`plugins/here.py`). So who may see and change what is decided in one place, and a plugin that forgets to ask can't show more than the person may see. Private details never get there.
- **What it asks for** (`permissions`) is said in words to whoever installs it (`plugins/asking.py`), and using anything else fails.
- **The check of its code** (`packages/code.py`) refuses other imports, names that start with an underscore, and ways to run a text as code. It isn't a wall: Python has none, and code that runs inside HoardStuff could get around it. It stops mistakes and makes what is odd stand out, for whoever reads the code before it is signed. A second process for each plugin would be a wall, but needs memory that a small machine doesn't have.
- **Its pages** are filled in by a template engine of their own, which finds none of our templates and gets nothing but what the plugin gives. No scripts, and no text marked as safe. `plugins/pages.py` puts the result in a page of ours, at `/collections/<number>/<plugin>/…`, last in `urls.py` so that no plugin can stand in for one of our pages.
- **A page that is only opened changes nothing:** writing fails without a form. All that a form changes is one transaction, so a fault halfway leaves nothing behind.
- **HoardStuff's own pages stay whole.** What they ask a plugin (`plugins/running.py`) is left out when it fails, and one that can't be loaded is left out altogether.
- **For every type:** a plugin that asks for `everywhere` needs no type that names it (`packages.EVERYWHERE`). `CollectionType.plugins` has those too, so the code that asks it knows no difference.
- **Parts on our own pages** (`plugins/parts.py`): with `shows`, a plugin adds to the page of a thing (`on_things`) and to the home page (`on_home`). It gets an `Around`, which is one person and all the collections they can see that the plugin is for, and only looks. HoardStuff decides where a part stands and who gets to see it: never on a public page, and never about a thing that this person can't see. Each person can move or leave out the one on the home page, like any other.
- **The same for other programs:** what a part shows is HTML, so it also says the same as plain data (`Shown.data`). `parts.data_of` and `parts.home_data` collect that, of many things at once.
- **Jobs** (`plugins/working.py`): with `jobs`, a plugin has work done every so many hours. It gets a `Work`, which has what things say but not whose they are, asks only the `websites` that its description names, and can write nothing but what it learned. One run asks at most 200 questions in at most five minutes, and the next goes on from there, since all jobs of the server wait for each other.
- **A plugin that asks websites by itself is never turned on along with others** (`installed.waits_for_yes`). Someone has to pick that one. Nothing must start to tell someone else what people have.
- **What holds things is shown by HoardStuff itself**, with the words of the plugin (`Words` in `bundles/kinds.py`): where copies are, putting a thing in while scanning or from its page, places, and the search. So a plugin for something else that holds things gets all of that by describing it.

## What goes with something else

An expansion is of no use without its game, so the shelf shows the game with how many go with it, and the game's page shows them. `CollectionType.additions` says what a type calls them ("Expansions", "Add-ons", or what someone typed for a type of their own). Empty means that the type has none.

- **Not a box set.** What is in a box was bought with it, and follows it in everything. An expansion was bought by itself, can stand elsewhere, be lent by itself, belong to someone else and fit several games. So it is an item like any other, and an `Addition` links it to what it goes with, any number of times.
- **An `Addition` can name a game that isn't here.** `base` is then empty, and its title and number at the source stay. When the game comes, `additions.settle` finds the two for each other, and a game that is deleted for good leaves its name behind.
- **How they find each other:** by what the source says (`Candidate.extends`), by the source's list of the game (`AdditionList`), and otherwise by name, for what calls itself an expansion: "Catan: Seafarers" goes with "Catan". Only within the collections of one person, on the same shelf first, and for video games on the same platform. When someone says that two don't belong together, `apart` keeps that.
- **An expansion without its game** stands on the shelf by itself, and its page says what is missing: "Goes with Catan, which isn't here". Only those who may change it read that, since someone can have linked it to a game that others can't see.
- `additions.standing` leaves out what goes with something that is among the same things. So a filter that finds only the expansion still shows it. Search, statistics, lists and places know every expansion as a thing of its own. "Pick one" suggests the game.
- **What is missing** is laid out like a series, by the same code (`series.spot_of`, `WholeSeries.matches`). It is asked for each game by itself and kept in `AdditionList`, with what someone left out. The page of a board game shows it openly. For a video game it is folded up, since that can be dozens of costumes. A public page never has it.
- Moving a game takes along what goes with it unless someone unticks that, removing and lending only if they tick it. What also goes with another game that stays, stays (`additions.that_go_along`).
- Everything that goes along gets a loan, or a date it was sold, of its own, so each can come back by itself.

## What was removed

`inventory/removing.py` puts things and collections in the bin (`binned_at`), marks things as sold, given away or lost (`Item.gone`), and brings both back. A job deletes what has been in the bin for 30 days.

- `Item.objects`, a collection's `items` and `Collection.objects` give only what is there now. Every page, count, search, list and share is built on those, so a removed thing can't turn up in one that forgot about it. A new query is safe by default, and one that needs the rest says so with `everything`.
- **Two traps.** Following a key the other way, such as `Personal.item`, or filtering another table through `item__…`, does reach removed things: add the conditions in `HERE`. And whatever has to reach every row, such as deleting an account, a type or a place, needs `everything`.
- A thing in a collection that is in the bin isn't marked itself, so that putting the collection back restores exactly what was in it. Nobody reaches it meanwhile, since pages start from the collections someone can see.
- A thing that was sold and then removed is in the bin as sold, and is sold again when it is put back.
- Anyone who may change a thing may put it in the bin and bring it back. Deleting it for good before its time follows `can_move`, since a manager shouldn't be able to destroy what is someone else's.
- What was sold, for how much and to whom follows `private.knows`, like what was paid. A total only adds up what is one's own or everyone's.
- Some copies out of a count become a thing of their own first (`copies.set_apart`), with their share of the price.
- Syncing remembers what someone removed here as something not to add again (`Link.added`), so that it stays away after the bin is emptied.

## Which database

SQLite for a home, PostgreSQL for a public site, and MariaDB for whoever already runs it. Looked at again in December 2026, open to anything, including document stores. Measured in one household with 10,000 things, on a server that held 310,000 for 3,000 people. The times are for the queries alone, in milliseconds.

| | SQLite | PostgreSQL 18 | MariaDB 11.8 | MongoDB 8.2 |
| --- | --- | --- | --- | --- |
| A page of 120 things in order | 1 | 7 | 4 | 3 |
| Count the things with two words in them | 16 | 47 | 46 | 27 |
| Read all 10,000 for the filters | 24 | 117 | 43 | 54 |

- **The store isn't what takes the time.** A page asks for one person's things, and an index finds those in any of them. Building the page takes longer.
- **Most of the data is relations:** who is in which family, what is shared with whom, whose a thing is, where it stands. The only part that differs by type is `data`, and a JSON column holds that. A document store would make the easy part easier and the access rules harder.
- **MongoDB in particular** has no foreign keys. Its Django backend lacks nested transactions, and transactions need a replica set. It needs a processor with AVX, which small home servers can lack, and a container of its own at every home.
- **A table of facets**, with a row for each author, genre and so on of each thing, was tried too. It counts a household's 10,000 things in 26 to 117 ms. Python now takes about as long, from what it keeps in memory. It also held 3.3 million rows for 310,000 things, more than half as much again on disk, and would have to follow every change to a field, a share or what is private. That is worth it once people with tens of thousands of things are common, not before.

**No PostgreSQL extensions.** What only PostgreSQL has would be missing at most homes, so it has to be worth a lot.

- `pg_trgm`, which comes with PostgreSQL, indexes parts of words. It didn't help someone searching their own 10,000 things for common words (54 ms before, 52 after), and saved 27 ms for a rare one. Searching all 310,000 at once went from 665 to 239 ms, but nothing in HoardStuff does that. It is the first thing to try if a public site gets a search across everyone's public collections.
- `pgvector` and VectorChord find things that are alike by comparing lists of numbers that a machine learning model makes from a text or picture. HoardStuff has no such model. One would allow "more like this", or recognising a thing from a photo of its cover, but it is much heavier than HoardStuff itself. That is the decision to make first. With thousands of things per person, comparing all of them is quick enough without an index, on any database.
- If that comes, `pgvector` is the one to start with. VectorChord builds on it, is made for many millions, and comes under the AGPL or the Elastic License, which don't fit with ours.

**`copy_database` moves everything to another database,** through the models, so it works between any two of the three. It runs in one transaction and compares the counts. The old database has to be at the same migration, and is only read. Tables of new apps come along by themselves.

**Fetch the numbers of the collections someone sees first, and then their things.** `Collection.objects.visible_to` inside a query for things made PostgreSQL and MariaDB read every thing on the server: a second for Editions on the one, almost seven on the other, now about a tenth. A test looks for it.

## Keeping the database right

Migrations bring a database up to date. `siteconfig/structure.py` finds what they can't: something that is missing although its migration ran, such as after a test build changed one, a failed update or a change by hand. It runs when HoardStuff starts and from **Server settings → Database**.

- **It compares with the models as they were after the last migration that ran,** so it can run before the others do. They then find what they expect.
- **It only adds and widens:** tables, columns, indexes, rules, and columns that take less than they should. Columns it doesn't know, other kinds of values and rows that break a rule are told and left alone. With SQLite, a backup is made first.
- **SQLite copies a table to change it,** and Django would leave out the columns it doesn't know. So with one of those there, only what can be added without a copy is.
- **A database of an old test build is refused** when a release has one migration in the place of several and only some of those ran. Django would leave that migration out and go on with the next (`structure.refuse_halfway`).
- **The built-in types** are compared with their packages, and saved again when they differ. That also happens after every update. Someone's own type with the name of a new built-in one stays theirs.

## Features that can be off

Loans, wish lists and lists are apps of HoardStuff's own, and a server can do without each. They aren't plugins: they have tables of their own, and the page of a thing, the search and the exports know them. Their switches are in the marketplace beside the plugins, so that there is one place for what a server has.

- **Each app describes its feature in `extra.py`** (an `Extra`): its name, what turning it off does, what the menu shows, and what there is now. `extras/` reads those, and the menu, the marketplace, the setup steps and the jobs go by them.
- **Off only hides.** No row is changed, so turning it on brings all of it back, public links too. Exports, backups and deleting an account never ask whether a feature is on: what people wrote down is still theirs.
- **Its own pages close by themselves.** `ExtrasMiddleware` goes by the app that a page is from, so a new page there can't be forgotten. Someone who is signed in reads that it is off. A public link says only that there is nothing.
- **Elsewhere the page asks** `extras.is_on("loans")`, as near to the source as possible: with loans off `loans.out` finds nothing, so no shelf, search or plugin shows that something is lent out.
- **Jobs name their feature:** `@every(minutes=60, of="loans")` waits while it is off, and is due at once when it is on again. Nothing is noted as told meanwhile, so what is late by then still gets its reminder.
- **A setting in the database,** since this code is loaded either way. So it counts at once, and the container's configuration can fix it. Packages need a file and a new start.
- **What there is now** is said before someone turns it off, by number only. An administrator may not see everyone's loans. Gifts on their own wish lists aren't counted, and the page says so whether there are any or not.
- **Deleting it is a choice, and never the one that is made for someone** (`market/leftovers.py`). Whoever turns something off is asked, can come back for it later, and can also do it for what was removed from the server, so nothing that somebody only tried stays for good. It takes the rows, the files it downloaded, its part of the home page, and its traces in what can be undone (`history.forget_all`), or Undo would bring some of it back. Each `Extra` has its own `clear`. A new table of a feature, or a new path in the history, belongs there too. What a service filled in belongs to the things by now and stays, and a type has nothing to clear: its collections are people's own.
- **Plugins share this where they can already:** `is_on` and `of=` take the name of a plugin too, and the page of a plugin says how many bundles there are of each of its kinds.

### Towards plugins for the whole platform

Plugins should in time be able to add to all of HoardStuff, not only to a collection. These three features are the measure for that: a place where a plugin can add something is good enough once one of them could use it. What each needs, and what there is:

| What a plugin would need | Who needs it | Today |
| --- | --- | --- |
| A switch, with what it hides | all | There, for plugins too |
| Work that happens by itself | loans, wish lists | Jobs that find something out elsewhere. They can't change what people have, or write to anyone |
| Pages that belong to no collection | all | Pages are at `/collections/<number>/<plugin>/` only |
| An entry in the menu | all | `Extra.menu`. Needs pages first, and a limit: a phone has room for seven |
| To keep something for a person, not a collection | lists, wish lists | `Bundle` always has a collection |
| To keep several rows about a thing, with days and people | loans | `Inside` only has a count and a part |
| A part on the page of a thing | all | There, to look at. What people do there, such as lending, is fixed in `item_page.py` and `item.html` |
| A mark on things everywhere, and a filter for it | loans | Fixed in `Item.lent` and `facets.py`. Bundles that hold things have a filter |
| A part on the home page | loans | There |
| Something to do with many things at once | lists | Fixed in `several_views.py` and `search.html` |
| Kinds of email that people can turn off | loans | Fixed in `notices.models.Kind` |
| Sharing with people and groups, and public links | lists, wish lists | `NamedList` and `public_links.py`, for our own code only |
| Exports and bringing them back | all | There for bundles, by themselves |

The order that makes sense is in the backlog. The three stay built in (decided January 2027): as plugins they would need to share things with others, show what someone can't open and ask any website, and then every plugin could ask for that, while only we change these three. What counts is that someone else's could do as much one day, with data of its own. Who may see what stays decided by HoardStuff, as with `Here` today: a plugin says what it wants to show, and never who gets to see it.

## Types, themes and plugins as packages

A type is a folder with a `collection.json`: its name, its words for one and more things, its shape, its fields, and which features it has. Translations are beside it, in `locale/`, as they are for every package ([Languages](#languages)). A theme is a folder with a `theme.json` in the same way. Ours are in the [marketplace's repository](https://github.com/raetha/hoardstuff-marketplace), under `collections/` and `themes/`, and plugins with features under `features/`.

- **No code**, but in plugins. A type or theme only describes. What HoardStuff does for a type has a name in `inventory/features.py`, and a package can ask for it by that name, nothing more.
- **Statistics** are in it too: what to add up, such as pages (`facts`), and which charts come first (`charts`). There are four kinds of chart: things counted by a detail, a number added up by a detail, how things spread over sizes, and the years they came out in. After those come the other details, by themselves. `inventory/statistics.py` draws them.
- **What others call things** is in it as well: which columns of a spreadsheet belong to which detail (`called`), what each is in the words of schema.org for exports (`schema`), what a search can be narrowed by (`asks`), and which shops may have one (`shops`, `shop_words`). A shop is only a link, over https, and nothing goes there until someone follows it.
- **A subtype** is a package with `of`, such as Magic for card games. It adds to one type and changes nothing in it: details, choices, statistics and what plugins need to know. There is one level. `is` says which things it is about, by a detail they have anyway: a card's game is its maker. So nobody picks a subtype, no column holds one, and adding or removing a package never touches a thing. Its details become fields of the type that say in `of` which things have them, and the form hides them for others.
- **`lookup`** is what a type's things are looked up as, and what its features, searches and shops go by. A type of someone else can have a name of its own there, and is filled in by hand until a service for it comes along. Or it has one of ours, and then ours says what is true of its things (`packages._by_lookup`), so that nobody's manga changes what books can do.
- **What a plugin needs to know** about a kind of thing is under `plugins`, by the plugin's name, such as the types of deck of a game. `packages/for_plugins.py` checks it for our plugins, and leaves what anyone else's is told to that plugin. A type works without the plugins it names, so it may name one that isn't there. Patterns can't have a repeat of something that repeats, since one of those can take forever.
- **An icon** is `icon.svg` beside the description. Nobody ever gets that file: `packages/icons.py` reads the paths in it and the few attributes that are known, and refuses the rest, so a script or a link in one leads nowhere. Pages draw the paths themselves (`plugins/marks.py`), which also gives our drawings the theme's colours. The marketplace's list has them too, so its pages show what isn't on the server yet without asking anyone for a picture. What has no icon gets the first letter of its name, as the types do that people make.
- **A theme has no icon and no screenshot.** Pages draw a strip and a small page in its colours, light and dark. So they are always as the theme is, also after a change, and for one that someone uploads.
- **One check for everyone** (`packages/checking.py`): for ours, and later for what someone uploads or offers to the marketplace. What it doesn't know is refused, never skipped, so a mistake in a name shows at once. It needs nothing but Python: `python -m hoardstuff.packages <folder>`. What it says is in English, for whoever makes a package.
- **JSON, not YAML.** Python reads it without another library, and it means one thing only: in YAML, `no` can be a word or a false.
- **A copy comes with every version** (`packages/included/`), so a server without internet lacks nothing, and a page never waits for a package. It is made by `scripts/get_packages.py` and never changed by hand: `from.json` says which commit it is from and has the fingerprint of each file, and a test compares them.
- **Read once, when HoardStuff starts.** Pages use the rows in the database, as they do for types that people make.
- **A newer one wins.** `packages/installed.py` finds the packages in the data folder, and `packages/__init__.py` takes the newest version of each that works, whether it came with HoardStuff or later. So an update of HoardStuff never brings back an older one, and one that is broken leaves the one that came with it.
- **Words are kept in English and translated where they show.** A package brings its own translations, since it can change between two versions of HoardStuff. What it lacks shows in English. The marketplace's list has the name and the description of each package in its languages too, so that people can read what something is before they get it. What is new in a version is only in English.

## The marketplace

The packages in the [marketplace](https://github.com/raetha/hoardstuff-marketplace) have versions of their own, so that a repaired service needn't wait for a HoardStuff release. `hoardstuff/market` gets them and has the pages; `docs/guide/marketplace.md` is about using it.

- **Its releases are plain GitHub releases.** One has a zip file for each version that is new in it, and `list.txt`, which names every package with all its versions and the release each is in. So there is no server to run, and older versions stay for whoever goes back. `packages/releasing.py` makes both, run by the workflow in that repository.
- **Two things are signed** (`packages/signing.py`). One is the list, so that nobody can offer something else on the way, and the number of the list only goes up, so an old one is refused. The other is each package, over the fingerprint of every file in it. That one stays beside the package and is checked at each start, before any code of it runs. Whoever gets a file into the data folder, with a changed backup for example, still can't have it run. Python would run what it finds in `__pycache__` instead of the code beside it, so that is taken away first (`installed.forget_compiled`), and no backup or zip file brings any.
- **Each signature is two,** Ed25519 and ML-DSA-65, and both have to be right. The second holds against a quantum computer, the first in case something is found wrong with the second, which is young. HoardStuff can't tell when a signature was made, so this had to be there before the first release: servers that trust Ed25519 alone would go on doing so until they are updated.
- **The key** for signing is a secret of the marketplace's workflow, and its other half is in `signing.KEYS`. It is one Ed25519 key. The one for ML-DSA is worked out from the same 32 random bytes, so there is only one secret to keep. A quantum computer gets from an Ed25519 public key to the number that signs, but not to those bytes, since a hash (SHA-512) is in between. The public key for ML-DSA takes 2 kB, so it comes with each signature and `KEYS` only has its SHA-256. For another key, first add its other half and release HoardStuff, and sign with it once servers had time to update.
- **Test versions** let a change be tried on a server before it is released. Each push to the marketplace's `dev` makes one of every package that changed, such as `1.0.1-dev.2612271430`: version 1.0.1 as it was at that minute, in UTC. They are in one release there, `testing`, which GitHub never calls the latest. A test build of HoardStuff (`TESTS`, from the build that its image was given) looks there instead of at the releases. What came with a test build has the time of its copy in the same way (`from.json`), so that the newer of the two is used. Its version may well not be released yet.
- **They have a key of their own** (`signing.TEST_KEYS`), which only a test build believes. The key for releases stays out of reach of whatever is on `dev`, and what a test build left in the data folder can't run once the server is back on a release.
- **Code without a signature** needs three things: `HOARDSTUFF_UNSIGNED_PLUGINS` in the container's configuration, which nobody can set from the browser, an administrator who showed just now who they are, and their tick that they trust it. It is in a folder of its own, which a backup only fills after a yes for that alone ("Putting one back"). Types and themes hold no code, so anyone's can be added. None can take the name of one of ours.
- **Which are on is a file** (`choices.json` in `/data/packages`) and not in the database, since packages are read before there is one. It names what is on, so all that an update brings is off. For types the database says it (`CollectionType.offered`), as collections may exist, and a type that is new there is off too, unless the file names it because someone just got it.
- **Servers from before that** had everything on but what the file named in `off`. `beginning.settle` runs at each start, after the database is up to date. Where the file has no answer in the new form, it writes down all that was on if there are accounts, and else that nothing is. A backup that was put back is a new start too, so an old one keeps what it had. Loans, wish lists and lists count as on where nothing is saved, for the same reason, and a new server saves that they are off.
- **Without that step**, as with `manage.py runserver` and in the tests, everything is on.
- **Never split a package** that people may have on without seeing to the new half: it would come as new, and be off.
- **A change counts from a new start,** since code can't be replaced while it runs. Gunicorn replaces its workers, which takes some seconds and signs nobody out. `.changed` gets another word with each change, so a process can tell that it is behind, and the page waits until it reaches one that isn't. Each new worker compares the types with their rows in the database.
- **It has one way in,** the menu of an administrator, since it isn't a setting. Subtypes stand under their type there (`catalog.nested`), so that nobody has to open a type to find out that there are any. Turning one on turns on its type (`catalog.needed_by`), because without that it adds to nothing.
- **Many at once** have a page of ticks (`catalog.turn`). It sends what was ticked when it was opened too, and only what someone changed is saved, so a type that came meanwhile, or what someone else turned off, stays as it is. Types that people here made are no packages, but are on both pages, since this is the only place where an administrator turns types on and off.
- **Types and themes are updated by themselves** by a daily job. What holds code waits for someone's yes, and the page says first what the new version can do that the old one couldn't. A version that someone went back to is held until they update it.
- **What is stored keeps its name.** The release refuses a package that lost a detail or a kind of bundle which people may have stored, one that changed without a new version, and one whose version went down.

## Whose word a detail is

`inventory/details.py` gives every detail of a thing one name, its path: `title`, or `data.pages`. `fields_of(collection)` lists them all, people's own fields included, so forms, history, import and export agree on what there is.

| On an item | Holds |
| --- | --- |
| The columns and `data` | What is shown, searched and sorted |
| `synced` | What the source last said, by path |
| `edited` | The paths where someone's own value stands |
| `changes` | What changed, when, and by whom or which source |

- Showing and searching read one place, and never need to combine two. The other option, keeping only the source's values and laying people's over them, would need that in every query on three databases.
- A refresh (`details.take`) updates `synced`, and what is shown wherever nobody has their own value. A value that is the same as the source's is nobody's own. A detail someone emptied stays empty. One the source stops giving stays as it was.
- Going back copies the source's value over and takes the path out of `edited`.
- Change a thing inside `details.changing(item, by=person)` or with `details.save`, which mark what is that person's and write the history.
- The history shows only to people who can change the thing. The rest of it is in "Undoing".

## Undoing

What someone does in one go is an `Action`, whether to one thing or to 2,000. Under it is an `ItemChange` for each thing, with what each detail was before and after. `inventory/history.py` writes both, and `inventory/undoing.py` does the opposite.

- **Wrap what changes things in `history.doing(person, kind, *things)`**, and say what happened with `history.tell`, which adds the button. It reads the things before and after, and keeps the difference, so the code in between needn't say what it does. That is why a new way to change something can't forget a detail. A thing that is only known later goes to `watch`, and a new one to `made`. `details.save` tells what a thing is by itself, also outside of an action, for what a source changes.
- It costs a query for each 500 things before and after, and little time: a change to 2,000 things takes a tenth longer with it.
- **Undoing asks each thing by itself**, with the rules of its own page, so nobody can undo what they couldn't do by hand. Whoever may change a thing may undo what someone else did to it.
- **What was changed again since stays.** Otherwise undoing something from last month would also throw away what was done after it. One single detail can be put back over that, from the thing's history, since someone then points at that very detail.
- **Undoing is an action too**, so it can be undone, which the pages call "Redo" (`Kind.REDO`). Undoing that is an `UNDO` again, and of such a row every other one counts (`undoing._mark`). The first one is only marked as undone when whoever did it undid it, or when nothing is left of it that only others can undo.
- Undoing something new puts it in the bin instead of deleting it. A copy that was set apart from a count is counted with the others again, if they are still alike.
- **Copies counted together** (`copies.join`) can be set apart again for 30 days. The other copy's row waits that long as it was, with `gone="join"`, and the change keeps the numbers of the rows that moved: its files, codes, loans, pictures and so on. `copies.part` gives those back. Such a row is no thing any more: `Item.everything` leaves it out too, and only `Item.joined` finds it. `Action.final` is only for what was joined before this was there.
- What an action did beside the things, in lists, on wish lists, to places and to someone's own side of a thing, is in `Action.also`. Only whoever did it sees that and can undo it.
- **Prices and notes in the history** follow who had the thing at the time (`undoing.hidden`): someone it was moved or given to doesn't learn what was noted before. Places go through `Places`.
- A picture that is taken away only gets a `dropped_at`, and `item.pictures` and `Picture.objects` leave it out. A job deletes it after 30 days. `Picture.everything` has them all.
- **Files, codes and loans** are rows in other tables, and reading those each time would cost every change more queries. So whatever changes them says so with `history.watch_rows`. `inventory/belongings.py` reads them, says who may know of them, and puts one back. Only the rows that differ are kept, so undoing one loan leaves a later one alone. Its `may` is asked both for showing and for undoing: a manager hears of a loan, but only whoever a thing belongs to hears what was answered to someone who asked for it.
- **Wishes** aren't things, and only their owner changes them, so they are in `Action.also` too (`wishes/undoing.py`). A removed wish keeps its links and its gifts. Nothing there reads a `Gift`, and nothing says that there is one.
- **Places** are in `Action.also` as well (`inventory/place_undoing.py`), since fewer people may know of a place than of what is in it. A deleted one is really gone, and is made again with the same number and code, so that its printed label works again. `places.take_away` tells what it moved, and that goes back if it is still where it went. So the things don't get a change of their own for it, as they never did. A place made by typing its name while changing a thing isn't an action on its own, and stays when that is undone.
- **Files on disk** wait 30 days as well: an attachment and a wish get a `dropped_at` like a picture, and the name of a replaced spine or wish picture goes in `OldPicture`. What someone removed still takes up their room, but makes way at once for something new, or removing wouldn't help when it is full.
- **It clears itself.** A job deletes what is older than `history_days`, a year unless the server's owner chose otherwise. 134,000 changes take about 18 MB.
- An export has what changed in what a thing is, but not the actions, or what was noted about a copy: those only mean something on the server where they happened.
- **Not covered:** bringing back an export, things that go along with someone who leaves a collection, what someone said about what is missing beside a game, collections and their fields, whole wish lists, wishes that an import brought in, and settings. Nor keywords from pictures: one that was taken away has its own way back on the thing's page. A collection has the bin.

## Where things are

A **place** is a name inside another place, to any depth: Home › Study › Shelf 2. That is how museums record it. CIDOC's [guidelines on location](https://cidoc.ics.forth.gr/docs/guideloc.htm) ask for units from general to specific, and for keeping them from the public, against theft. They fix no set of levels, so there are none here either: a box can be in a room or on a shelf, and an address is a note on whichever place has one. The guidelines also tell where a thing is now from where it normally is. Here its place is where it belongs, and a loan says that it isn't there now (see "Lending").

- A place belongs to one person or one **family**, and so does all that is inside it. Whoever may see the place may know what is in it, if they can also see the thing. Nothing else counts: not managing the collection, being in a group of friends, or running the server.
- A new place is the family's when someone is in just one, and otherwise only theirs.
- `places.Places(person)` holds the places that person may see. Pages, search, filters and forms all go through it, and whatever it doesn't know is left out as if it weren't there. Places are therefore not in `search_text` or `fields_of`, and the history only names one after asking `Places`: an export has to add them itself, with `Places` for whoever asked for it.
- **Saying where a thing is now** isn't only for who may change it. Whoever adds to its collection and is in a family with its owner may too, since they share a house and a thing that was put elsewhere is otherwise lost to everyone. `Places.can_put_in` has the rule, `open_to` the places to pick from, and `can_put` stays the one for who may change the thing. They can only name a place of a family that its owner is in as well, or the owner would no longer see where it is. For everyone's things, that is the collection's owner. They can't clear the place, only undo what they said, and can't put some of several copies elsewhere, since that makes a thing of its own. What is somewhere they can't see stays there.
- There is one place for each thing, not a usual one and a present one. The history has the one before, with who changed it, and Undo puts it back.
- Someone who may change a thing but can't see its place isn't asked about it, so saving doesn't lose it. Only the thing's owner is told that it is somewhere they can't see, and can choose another place.
- Anyone in a family adds, renames and rearranges its places. Its managers delete ones that aren't empty, and decide whether a place stays the family's.
- `places.from_text` turns "Study > Shelf 2" into places, for typing. For files from other trackers, `places.from_a_list` also takes a text that can't be a place, and keeps it in a place's note: put in the thing's own notes, others could read it.
- **Labels** (`inventory/labels.py`) hold `/at/` and the place's `code`. The code is random and not the place's number, so that a label never opens some other place after a server started over. It gives no access: `at` asks `Places` like any page, and a place someone can't see gets the same answer as an unknown code.
- Things have labels with the same address, and their code is a tag (see "Tags"). A code that this person can't find, for whatever reason, leads to the scan page, which offers to put it on something.
- The scan page takes only the code from a label and looks for it here, whatever server the label names. So labels survive a new address, and a stranger's QR code can't send anyone elsewhere.
- Labels are laid out by the stylesheet, with a named `@page` for each paper size. A new layout is a line in `LAYOUTS`, and a new paper size also needs its `@page`.

## Tags

A `Tag` is a code on one item or one place (`inventory/tags.py`). A barcode finds every copy, and a tag finds one.

- **Codes aren't unique on a server.** Two homes can both buy stickers that start at 0001. `tags.holders` finds what the person who scans can see, their own things and places first (`private.knows`), and others' only when they have none. Only their own keep a code from being used twice.
- **A tag names one thing, and identical copies are one item with a count.** So a tag on one of several sets that copy apart (`copies.set_apart`). The other option was a table of copies under each item, which every page that shows a place, price or condition would have to know. Someone can also say that the tag is for all of them, as on a bag.
- **Any text is a code.** It is kept as it was read, and looked for by `key`, which is the same for large and small letters and for every way of reading a barcode. If two only differ in letters, the exact one counts. A code from here is only the eight letters, whatever address came with them.
- **A product's barcode is refused as a tag**, since it would hide the other copies.
- Labels without a name are codes that nobody has yet. They aren't kept: a scan of one is like that of any unknown sticker.
- Codes are shown and exported for whom `private.knows` says, and never in the offline copy.
- The scanner takes a barcode of a product or a label from here at once. Any other code counts only after 0.7 seconds without one of those in sight, because boxes have a maker's QR codes too.
- **Scanning into a place** (`inventory/moving_views.py`) posts each scan and loads only the answer, so the camera stays open. The last 30 moves are in the session, each with the number of its action, for undoing them. A tag decides by itself, and a barcode that several things have asks which.
- **NFC** in a page is only there in Chrome on Android. Phones open an address on a tag by themselves, so written tags hold the address of a label.

## Finding and counting

`inventory/facets.py` sorts things into piles by any detail: author, genre, decade, shop, place, or a field someone added. Search narrows by the piles and statistics count them, so both read a thing the same way, and each bar on the statistics page links to a search for exactly what it counted. The tests follow every one of those links.

- It works in Python over the things someone can see. Genres and authors are lists, which SQLite and MariaDB can't filter inside JSON, and one way of counting for three databases is worth more than speed that a household doesn't need. "Which database" says what would be next.
- `inventory/things.py` fetches everything someone can see in one go, as things with only the columns that this needs, and keeps it until something changes ("What is kept in memory"). With 10,000 things that takes 0.2 seconds and 17 MB, and then each filter, order or page about 0.1.
- Thousands of things share a few authors and genres. So a facet says two things: how to pick the value from a thing, which has to be quick, and which piles a value goes in, which is worked out once for each value.
- A pile's key is its name with only letters and digits, so "J.R.R. Tolkien" and "J. R. R. Tolkien" are one author. The pile shows the spelling most things use.
- A detail shows up as a filter by itself once it splits the things in view. New fields and types need nothing extra. One where every value is different, such as a catalogue number, stays away.
- Statistics start with what is someone's own or everyone's. What a friend paid, and where, is not counted, even where their collection is in sight. Places only come from `places.Places`.
- LEGO sets have charts of their own (`Page.lego`), which count pieces or sort by size. Those link to a search too, with a range where there is no pile.
- How far someone is and their rating are read for the person who asks only (`tracking/progress.py`). What nobody said anything about is "new". Finishing one edition finishes the others, found by `work_key`, unless their number or seasons differ, so search and an item's own page can say different things about a second copy. A step is called by the words of its type, or by words for every type when the collections in view disagree.
- **What a thing is about** (`inventory/subjects.py`) leads to one page with everything that matches, of every type (`/matching/`). That is its series, the fields its package marks as `subject`, its maker where the package has `maker_is_subject` (a LEGO theme, a card game), and the keywords from its pictures. In a type that someone made, and among fields someone added, it is every list. Authors, artists and publishers lead to a search for just that detail, and a set of cards to that set, since they aren't what something is about.
- A detail with exactly that name goes first, then one with the name inside it, then a title. Each thing says which it was, because the last two can be wrong. A single word, such as City or Alien, is in many titles that have nothing to do with it, so a title has to begin with it. Names are compared by their words, without accents, punctuation or the year a comic began.
- `/search/?matching=` has the same things, for filters, lists and changing several. A search by one facet, as statistics link to, stays exact.
- **More of the same name** (`inventory/namesakes.py`) shows a few of the other types below the things of one theme, card game or series, and leads to that page.
- "Pick one for me" suggests from what a search finds (`inventory/picking.py` has what it leaves out). It sends the browser on to an address with the thing in it, so reloading and going back show the same one, and the ones shown before are in the address too. Nothing is stored.
- None of these pages has a public version.

## Keywords from pictures

What is in a picture is recognized by a plugin with the permission `pictures`, so that people can find every painting with flowers. Ours is `picture-keywords` in the marketplace's repository: its [docs/picture-keywords.md](https://github.com/raetha/hoardstuff-marketplace/blob/dev/docs/picture-keywords.md) says which model it is, how a word or a phrase fits, and how well that does. The plugin (a `Sight`, `plugins/features.py`) only calculates. `hoardstuff/seeing/` does the rest: it gets the model, goes through the pictures, keeps what comes out and shows it.

- **It is off at first,** since it downloads 380 MB or more and uses a small machine's time. One thread, half a minute at a time. Without the plugin the settings don't mention it, and what was found is kept for when it comes back.
- **The model** is three sizes, each in two halves: one looks at pictures, the other reads a phrase. The plugin's `plugin.json` says under `sees` where each is, how long, and its hash. `fetching.py` gets it a piece at a time and compares the hash before the plugin sees any of it. The plugin then writes what it needs of it to a file that HoardStuff opened, so it never opens one itself.
- **Which things:** the types whose package names the plugin, with the groups of words that fit (art, jewelry, furniture and stamps), and people's own with all words. Those are the ones whose details people fill in themselves. A book's or film's genre says more than its cover.
- **Running again:** `Look` has each picture's numbers and which model they are from. Another model or size (`fetching.chosen()`) means looking again. Other words or limits (`version` of the plugin) only mean judging the same numbers again, which takes seconds. The old keywords stay until a picture had its turn.
- **Kept apart from what people say.** `Keywords` is a table that only this writes, and nothing here writes a detail, a tag or a list. What someone took away is in `dropped`, which no model or update changes. It goes along in an export; the keywords themselves don't come back from one, because they are worked out again.
- **Who sees them:** whoever sees the thing in HoardStuff, since they see its pictures too. Never a public page.
- **What it needs is told first.** `hoardstuff/needs.py` works out the download, the free space to set up, what stays and the memory. All of it follows from the size of the file, which for a model is fixed in the plugin's `sees` and for the list of cards is asked from its server once a day. What can only be measured is in that file or in the `plugin.json` of whoever downloads it, and `scripts/check_needs.py` measures them again, weekly in CI and before a release. A new download that people turn on goes the same way: `needs.Needs`, `_needs.html`, and `fits()` before it starts.

### Searching for any phrase

The second half of the model turns a phrase into the same kind of numbers. It is three times as large as the half that looks, so it has a switch and a download of its own, and is deleted when that is off.

- **How well a picture fits** comes from the plugin, as how much better than usual. `FITS` and `PERHAPS` in `phrases.py` say what is enough: when few fit, up to six that come close are shown apart.
- **The search page doesn't wait.** Its own results come first, and then it asks `/search/pictures/`, or shows a link where there is no JavaScript. The numbers of a phrase are kept for 30 days under a hash.
- **It only looks at pictures of things that `things.seen_by` gives**, and never on a public page.

Anything else that needs a picture's numbers uses the ones in `Look`, or `look` of the plugin.

## What is kept in memory

People look around far more than they change something, and ask the same again: the next page of a search, another filter, a hundred covers. `kept.until_changed` (`hoardstuff/kept.py`) keeps what a function answers until something in the database changes.

- **Every write makes all of it old,** whatever table it is in, because `kept.py` sees each statement on its way to the database. Nothing has to say what an answer depends on, or remember to throw it away. Some answers that were still right go too, but a stale one could show someone what isn't shared with them any more. Only sessions, the list of devices, tokens of programs and the times of jobs don't count (`QUIET`), so nothing that is kept may read those.
- **Nothing is kept inside a transaction,** which may never be finished, and what others kept becomes old once it is.
- **A word that each change replaces** tells whether something changed. It is in `.changes` in the data folder, so other workers and commands such as `demo` count too. With Valkey it is there instead, for several containers. When it can't be written, nothing is kept.
- **One answer is worked out at a time.** Python runs one thread at a time, and SQLite gives way to another thread at every row. Four people who searched at once made each other wait: 40 seconds for what takes 10 one after the other. The second person now waits for the first, and often finds the answer there.
- **What is kept is shared** by everyone who asks, so it must not be changed. Pages that show or save a thing fetch an `Item`.
- What the lookup sources answer is apart from this, and kept for a day ("Lookups"). That is why adding a second edition from the same results asks nothing again but what is only known for that edition, and its cover.

## Who can do what

One set of rules covers one person, a family, friends and the public. A collection starts private, and is opened up in one of three ways.

| Shared with | Meant for | What is different |
| --- | --- | --- |
| Nobody | One person | Nothing about owners or groups shows |
| A **family** group | A household | A new collection for it is `joint`: things are everyone's unless marked. Its managers can change everything the family adds to, and pick what it collects |
| A **friends** group, or single people | A club, a shared game library | Each person's things stay theirs. Managing the group only means deciding who is in it |
| A **public link** | Anyone | Looking only, without an account |

| In a collection, a | Looks | Adds | Changes | Moves things out |
| --- | --- | --- | --- | --- |
| Viewer | yes | | what they own | what they own |
| Member | yes | yes | what they own, and everyone's things they added | the same |
| Manager | yes | yes | everything | what they own, and everyone's things |
| Owner of the collection | yes | yes | everything; also its settings, sharing and deletion | what they own, and everyone's things |

- The most that any share gives someone counts. A family's managers are lifted from member to manager, never from viewer, so showing a family your books doesn't let anyone change them. People join a family only by saying yes (`Invitation`), because a family shares where things are, and new places are its own by default. Nothing counts them as in it before that. A group of friends can't be turned into a family once others are in it or share with it, since they weren't asked.
- In a family, whoever adds to the collection may also say where a thing is now, whoever it belongs to: see "Where things are". That is the one thing they can change on it.
- Only its owner can move a thing that has one, or who looks after them, because moving can take it out of everyone else's sight. It goes to a collection of the same type that they add to, and stays theirs.
- What was paid, when and where, notes and fields marked `private` are for a thing's owner and the collection's managers. For everyone's things, that is whoever adds to the collection. `inventory/private.py` has the rule. `private.withhold(person, *items)` blanks them in memory before a page, a facet or an export reads them, and such an item refuses to be saved. They are in `private_text`, not `search_text`, and searching, ranges and statistics use `private.known_to`, so nobody can find out a price by asking for it. A type's private field is never what a collection is narrowed by. Whatever is shown without `withhold`, such as a format on a list, is read with `item.open_value`.
- Running the server opens nobody's collections or groups.
- A public page is made from the same templates with `Collection.public` set. It leaves out places, prices, notes, barcodes, owners and added fields, and searches only titles and makers, so a search can't uncover the rest. The address holds a random token, and `public_links` in Settings stops all of them.

## Several things at once

`inventory/several.py` changes, moves and removes many things, and `several_views.py` has the two pages: tick, then say what.

- Each thing is asked by itself (`can_change`, `can_move`, `Places.can_put`, `Places.can_put_in`), with the rules of its own page. What may not be changed is skipped and counted, not refused, since a shared shelf is usually a mix.
- The numbers of the ticked things travel in the page as one field. In the session, two open tabs would swap theirs. They are only a wish: `open_all` finds them again among what the person can see.
- Things are saved one by one through `details.save`, so history, search text and what follows a box stay right. 2,000 things, the most in one go, take about 2.5 seconds on SQLite, in one transaction: all or nothing. Undoing it takes as long.
- A thing in a box is saved after its box and holds the very same object as `box`, or it would put back what the box just changed.

## Several people at once

Everyone in a household can be busy with the same shelf, on more than one device each. A page reads something, someone else changes it, and then the page saves. What keeps that right is in `together.py`:

- **`save()` writes only what was changed** since the row was read (`together.Model`, which every model of ours is). Django writes every column, so the last one to save would put back all that others did. A row that was deleted meanwhile raises `NotUpdated` and isn't made again. After an `update()` through a query, `save()` doesn't know what is in the row: use `thing.write(…)` for a few columns of something you have at hand.
- **A thing is held while it changes.** `history.doing(person, kind, *things)` locks the rows of the things and of what is in their boxes, and brings the ones it is given up to date, so that a count or a list of fields starts from what is there now. If one was moved, removed or given to someone else since it was opened, nobody knows whether this person may still change it: that is a `Clash`. Where one thing decides about another, both are given, such as a box and what goes in it.
- **What several rows have to agree on is held by one row above them:** the places of a person or family by that person or family (`places.hold`, `Places(user, change=True)`), or two could each put a place inside the other's and lose both; who manages a group by the group; who runs the server by those who do; what someone noted for themselves by that person. `together.held` does the locking. Ask the question again after it, since the answer from before may be old.
- **What is about to be deleted is held with `leaving=True`** where things that point to it have to go elsewhere first, such as what is in a place (`places.take_away`). PostgreSQL otherwise lets others point to it until the last moment, and deleting it then empties that. It can't show what someone else hasn't finished, so look for such things again after holding it.
- **A form that was open meanwhile** says what it showed (`as_opened.py`, `{{ form.opened }}`), as a short digest for each field. What only someone else changed stays, what only this person changed is saved, and where both changed the same field the form asks: it shows what is there now and keeps what was typed. A form about something that several people can change needs `AsOpened`, and a test finds one without it. The settings of the server do the same with `<name>_was`, but don't ask: the last administrator is right. So is the last one to save the form of a plugin, such as a deck's.
- **What still clashes** is told in plain words (`ClashMiddleware`, status 409): two who wait for each other, which a database ends by refusing one, a row that was added twice, or one that is gone. The transaction is undone by then, and a popup keeps what was filled in. Nothing is tried again by itself, since what someone meant may not be right any more. These also go in the log, because a mistake in the code can look the same.

SQLite lets one transaction at a time write (`IMMEDIATE`, and waits up to 20 seconds), so most of this can't happen there within a transaction, but all of it can between opening a page and saving. So keep transactions short, and ask no other service within one.

`tests/test_together.py` goes through this one step at a time. `scripts/test_together.py` has several people really do it at once, on a database of its own: one kind of clash after another, and then everything at random. CI runs it on all three databases.

## Lists

A `ThingList` (`hoardstuff/lists`) holds things from any collections its owner sees. Tags and lists are one idea here, since a tag is a name with things under it, and two ideas would each need sharing, filtering and a page. Favorites is a list that everyone has, with a button of its own.

- Lists belong to one person, who can let others add to them (`ListMembership.adds`). Labels for a whole family are a field on the type, which already shows for everyone and works as a filter.
- An entry only says that a thing is in a list, never that someone may see it. `lists/showing.py` works that out on every request, for pages and pictures alike: a thing shows if whoever added it can see it now, and the viewer either can too or it is one that whoever added it could show anyone without a list, by sharing the collection or by moving the thing to their own (`may_open`, which a test compares with `Item.can_move`). So a list can't pass on what someone else shared, and nothing has to be cleaned up when a thing moves or sharing ends.
- Whoever sees a thing only through a list gets it with a copy of its collection that has `public` set, so everything that a public page leaves out stays out. `item.door` makes its links lead into the list.
- Every entry goes by the rights of who added it (`added_by`, empty for the list's owner), never by those of the list's owner. So the owner sees what others added as anyone does, and who adds a thing decides about no more than they could already. An entry stops counting while whoever added it can't open the list (`ListEntry.objects.standing`), so ending a share or leaving a group needs no cleaning up.
- A thing is in a list once. When someone adds what is there already, the entry becomes theirs only if that shows it to more people (`keeping.put`).
- Others' lists are offered with their owner's name, and only that label picks them. A bare name is always one's own list, so nobody shows a thing to others without meaning to. What an import tags goes to one's own lists only.
- Searching a list looks at titles and makers only, as on a public page, for whatever the person sees only in the list.
- What a search finds goes in as it is then. A list that followed its search would show things to others that nobody chose to show, and tell them when a price or place changed.

## What things are worth

`Item.value` is what someone says all copies are worth, with the day they said so. A `MarketPrice` is what a service said one copy sells for. `item.worth` is the first, or else the second. `inventory/values.py` does the rest.

- Both are as private as what was paid. A market price reaches a page, a file or a sum only as `item.market`, which `values.tell(person, *items)` fills in for whoever may know it. Nothing should read `item.market_price`.
- Market prices are a table of their own, since a job rewrites them all the time and most things have none. They aren't a detail with a source either: they have no history, and nobody corrects them.
- PriceCharting, BrickEconomy and Numista allow only the subscriber's own use. Such a key is `personal`: everyone has their own, `MarketPrice.holder` says whose it was, nobody else sees the price, not even a manager, and it goes with the key. For what is everyone's, the collection's owner is asked for one.
- A card's price is for one printing and finish, ungraded, in English and in good shape. `as_priced` in `plugins/looking.py` turns away the rest, since a price that is far off does more harm than none.
- A price is converted when it comes in, at the European Central Bank's rate of that day, and kept with the currency. So showing one never waits for the network. After the server's currency changes, prices in the old one stop counting until they were asked for again.
- A thing is asked about when it never was, when the answer is old, or when the thing changed since: another grade or finish has another price.
- What someone adds or changes by hand is asked about at once (`values.soon`, or `filling` once its details are known), and its page waits for the first price. Imports and syncs leave it to the job, so that many cards share a request.
- Each plugin says how old its prices may get (`price_days`) and how many things one request can be about (`prices_together`), since the services differ a lot: Scryfall takes 75 cards, BrickEconomy allows 100 sets a day. The setting is empty by default, and a number in it counts for all.
- `found_at` is when a price was found and `asked_at` when a service last answered. Without a new price the last one stays, as long as `found_for`, a digest of what the services are told about the thing, is the same: a price for another grade does more harm than none. Every place that shows a price shows `found_at` too, or `item.worth_on` where someone's own value counts. A sum names its oldest.
- `values.page_of` leads to today's price. A plugin works that address out without asking (`price_page`), so it is there without a key and when a service has had enough questions.
- Whole price lists aren't fetched. Scryfall's file is about 460 MB for a few hundred cards that someone has, PriceCharting's needs its dearest subscription, and Numista forbids copying its catalogue. Its licence also forbids storing things to save requests, so the number of a coin's issue isn't kept, though that would halve them.
- The insurance report (`inventory/report.py`) holds what is someone's own or everyone's, and their family's if they ask. It adds up what things are worth, or what was paid where that isn't known, and says how much is which. It is a page to print, because every browser can save that as a PDF and the image needs no PDF library.

## Lending

A `Loan` (`hoardstuff/lending`) says who has a thing, since when, and until when. It is out while `returned_on` is empty. `lending/loans.py` has the rules, and every page goes through it.

- Loans are rows of their own rather than columns on an item, so a thing can be out in part, when there are several copies, and keeps who had it before. `keep` locks the item, so that one copy can't go to two people.
- Who has a thing is known to the same people as its price (`private.knows`), and to the borrower. Whoever else can open the collection learns that it is out, since they would look for it otherwise. `loans.tell(person, *items)` gives each thing `lent` accordingly. Public pages never call it.
- The borrower sees the title of what they have even when they can't see its collection, because they are holding it. Nothing leads from there to its page.
- Managers may note a loan, as they may change everything. A `BorrowRequest` is answered only by whoever the thing belongs to.
- A collection can be marked `not_for_lending`, by its owner: `can_ask` is then false for everyone. Loans can still be noted, and what was asked before waits for its answer, or for whoever asked to take it back.
- A person has one request for a thing at a time. The answer stays on it until they put it away, so they hear of it without email too. Noting a loan to someone who had asked answers them too.
- When a borrower deletes their account, open loans keep their name as text. Finished ones and requests go.

## Wish lists

A `Wish` (`hoardstuff/wishes`) is a table of its own, not an `Item` with a mark. Everything that reads items, such as search, statistics, export, sync and copies, would otherwise have to leave wishes out, and one place that forgot would show a birthday present as owned. A wish keeps the `Candidate` it was found as, so that it becomes a full item without asking the source again.

- A wish list belongs to one person and shares its base (`NamedList`) and sharing form with lists. Unlike a list it holds nothing of anyone else's, so whoever may see it sees all of it.
- **Gifts** are read only in `wishes/gifts.py`, which turns the list's owner away, on the public page and in the API too. The owner isn't told that something is marked, nor stopped from deleting it: a warning would tell. Someone without an account is known by a random key in their session.
- **Shop searches** (`stores.py`) are plain links by a type's lookup, so nothing is asked at a shop. The link to a product's own page at Amazon is described below. **Prices** come from pages that people linked to, when they have schema.org or Open Graph data (`pages.py`), fetched like covers: public https addresses only, with limits on size. Amazon's product API is only for members of its partner programme with sales, and its conditions of use rule out programs that gather data from the pages, so those are never asked for.

## Pages at Amazon

`inventory/amazon.py` works out the address of a thing's product page, for things and wishes alike. Nothing asks Amazon: its Creators API needs an Associates account with 10 sales in the past 30 days, and its conditions rule out programs that read its pages.

- `Item.amazon` is a detail like any other, so it has a history, and a refresh never replaces what someone pasted. It holds the page someone chose (`amazon.co.uk/dp/…`) or only the number a source gave, which doesn't say for which country it is.
- The order is: the page someone chose, the ISBN-10 of a printed book, then a source's number. Only the last gets a search beside it, since that product may have another number in the server's country.
- Sources give a number only for an edition, never for a work: MusicBrainz' releases, Open Library's editions, and the product UPCitemdb has for a barcode. Wikidata has some for whole films and games, which would lead to another edition than the one someone has. IGDB has some too, not used since that couldn't be tried without a key.
- Short links (`amzn.to`) are refused, because finding out where they lead means asking Amazon.

## People who don't sign in

A small child has things, but no use for a password. Such a person is a row in `User` like everyone, with `looked_after` on, so owners, filters and exports need nothing of their own (`groups/looking_after.py`).

- **`is_active` is off for them,** so whatever signs people in, invites them, emails them or sends them links leaves them out by itself, also what is written later. A flag that each of those had to ask for would be forgotten somewhere. They have no password or address, and a random username that no page shows.
- **Each is in one family, the one that added them.** They can't say yes to another. Its managers look after them: they move their things (`acts_for`) and answer who wants to borrow one. What those things cost is still only for the collection's managers, who in a family's own collections are the same people.
- **Only their family can pick them by name** (`User.objects.to_pick`). Everyone else on the server isn't shown who has children here. Whoever runs the server sees them on the page with all accounts.
- **A family's manager can let them sign in,** also on a server where only whoever runs it adds accounts: a parent decides when. It needs a fresh sign-in, as everything about signing in does. The email for that has no name in it that someone typed, and one person can send five in a quarter of an hour, or an open sign-up could be used to send strangers a message. It is for good: once it is their account, nobody takes it back.
- **Nobody is left without someone.** They can't be taken out of the family, it can't be deleted or become a group of friends, and the last other person in it can't delete their account. Each time the page asks to let them sign in or delete them first, since either is for a person to choose.
- A collection whose owner leaves never goes to one of them, since they couldn't open it. It goes to someone in their family.

## When someone leaves

`accounts/leaving.py` deletes an account in one transaction, or not at all. The rule: what is someone's goes with them, and what is someone else's, or everyone's, stays.

- What is in the bin, and what was sold, given away or lost, is deleted with the account, straight away. An heir only gets what is there. What others have in the bin outlives the account of the collection's owner, also when the whole collection was in the bin.
- Only a family is asked whether things stay. Friends each look after their own things, so there they always go.
- A collection's owner can't take other people's things along. The collection then goes to whoever can already do most in it among those who add to it or have things in it, so that nobody gets to see prices and notes who didn't have to. Splitting it into one collection for each person was the other way, and would break up a club's library because one person left.
- The fields that its owner had added go to the new owner's type, if a thing left in it uses them.
- A server with other accounts always keeps someone who runs it. The last account may go, and then the server starts as if new, with its settings.
- Everything not named in that file goes because its foreign key cascades, or stays without a name because its key is set to null. So a new table with something personal needs `CASCADE`, and files need removing themselves.
- Tokens for linked accounts are deleted here, not withdrawn at the service, the same as with **Unlink**.

**Leaving a collection or a group** (`inventory/parting.py`) deletes nothing, so it only asks where someone's own things go.

- It asks about the collections they won't see any more. What they still see through another share, they can still move one by one.
- Only `Item.owner` counts as theirs, as when an account is deleted. What is everyone's stays, also what they added: one person leaving shouldn't take apart what a family bought together.
- Staying behind is no dead end. `left_behind` finds things whose owner can't see their collection, whoever ended the sharing, so nothing has to be stored about it. The page for that names the collection and its owner, and nothing else in it.
- A thing in the bin still points to the box it was in, which can be someone else's by now. That is cut when either moves, because putting a thing back takes it to its box.
- The new collection is suggested unless they have one that nobody else sees, so that leaving never shows things to others by itself.

**Someone else's account** is deleted by the same code (`RemoveForm`). Whoever runs the server still doesn't learn what the person had, so the page names no collection, and asks one question for everything shared with a family.

## Backups

`hoardstuff/backups` makes them, keeps the last few and puts one back.

- **A backup is a folder that could be a data folder,** with a SQLite database in it whichever database the server uses. The image has no `pg_dump` or `mariadb-dump`, and theirs would only fit the same database again. SQLite makes its own copy while in use. From the others everything is read in one transaction that sees a single moment (`repeatable read`), with the code that `copy_database` uses.
- **Everything in the data folder comes along,** except what is named in `making.LEFT_OUT`, so a new kind of file can't be forgotten.
- **Files are hard links** to the same file in the backup before, or to the stored one itself, so a daily backup of many pictures costs next to nothing. That only holds because what is in `MEDIA_ROOT` is written once: a changed picture gets a new name. Everything outside that folder is copied when it changed. Files are copied before and after the database, so every file it names is there.
- **The making runs in a process of its own,** the `backup` command. Reading a large database would slow every page down, and the copy needs Django to know a second database, which the process that serves pages shouldn't.
- A backup counts once its folder has its final name, after its database was checked. Only then do old ones go, so a disk that fills up never costs the last good one.
- How the last try went is in `backups.json` beside the database and not in it, because the database may be what is wrong.
- **A download can be locked with a password** (`locking.py`), in the [age](https://age-encryption.org/v1) format, so that it opens without HoardStuff too. It is locked while it is sent. What is kept on the server isn't: the data is beside it, a nightly backup would need the password stored there as well, and locked files can't be shared between backups.

- Whoever may download a backup can read everything in it. They could already get into any account with a password link, but not unseen, so a download asks who is there and is written to the log.

### Putting one back

This replaces everything for everyone, so nothing may be half done, whatever happens.

- **Most of it is done while people go on.** `restoring.prepare` unpacks the backup beside the data, checks it, updates its database to this version and tries every table. Only then is someone asked to say yes, with what is in it on the page. Their yes names what they saw, by a random key.
- **It happens while nothing serves.** `asking.go` notes `go` in `restore.json` and stops gunicorn. Its main process then runs `entrypoint.py` again (`serving.on_exit`) instead of ending, so the container doesn't stop and needs no restart policy. That takes the lock which says that HoardStuff runs, `/data/.running`, makes a backup of what is here now, puts the other in, and starts over once more, since everything it had read may be another. Several workers are no trouble, because all have stopped.
- **`closed.py` answers meanwhile,** with 503 and a page that goes on by itself, and with "ok" for the health check, or something might restart the container halfway.
- **It can be cut off at any moment.** What goes and what comes is written down before the first file moves. Everything is a rename, and calling `put_in` again goes on where it was. After three tries, or when anything fails, all is moved back. With PostgreSQL or MariaDB the files go first and then the database, in one transaction, so a refusal there takes the files back too. A test cuts it off at every rename.
- **`restore.json` isn't in the database,** which is replaced on the way. A step that nobody finished is forgotten at the next start, and after a day.
- **Anyone may have made the file.** `unpacking.py` writes only plain files, only where a backup's files go, never the address of the database, `PLUGINS_DIR` or what Python compiled, and stops while there is room on the disk. The name of what is at the top has to be plain: a disk of a Mac or a Windows computer takes `Database_url` for `database_url`. What can't be checked is whose accounts are in it, so the page says to trust whoever made it, and names who runs the server there and not here.
- **Only the rows of its database are used.** A SQLite file has its layout as SQL, which SQLite runs when it uses the file, and most of the holes found in SQLite are in the parts that a layout can call on. So `doubting.py` first turns on SQLite's own guards and refuses any layout but plain tables and indexes: no triggers, views, virtual tables (such as FTS5) or generated columns. SQLite's check of the whole file comes after that, since it runs code of virtual tables too. Then the backup is brought up to date and its rows are copied to a database that HoardStuff makes itself, with the code of `copy_database`. That takes about 6 seconds with 10,000 things. Rows that contradict each other are refused.
- **A changed backup is told by its seal** (`sealing.py`). `files.sha256` has what each file comes to, and `backup.json` a seal (HMAC) over that list and itself, made with `backup_key` from the data folder. That key and `secret_key` are never in a backup, or whoever changes one could seal it again, or make links that sign them in. A seal that is wrong refuses the backup; no seal, or another server's, says that HoardStuff can't tell, as an attacker can always take a seal off. Whoever can write to the data folder has the key, but also everything else. We didn't sign with a public key: a new server wouldn't know whose it is, and a password on the download already answers that.
- **Packages come back as they were,** with `choices.json`. Signed ones are in the backup whole, so that it doesn't take the marketplace or internet to get the same versions again, and are checked at each start. `carried.py` tries each before someone says yes, and the page names what this server won't use.
- **Plugins without a signature need a yes of their own,** by name, and a server that allows them. Otherwise whoever made the file could run anything here. So `backup.json` says which there were: one that doesn't say so is older, and then those on the server stay. They never come from a backup whose seal is wrong.
- **Everyone is signed out,** since a browser that was signed out after the backup was made would be let in again.
- **An upload goes straight to the data folder,** like an export. `BodyLimitMiddleware` asks for the confirmation before it comes in, since a large one takes longer than a confirmation lasts.
- **A new server does the same from its setup steps** (`setup_backup` and after). `backups/stepping.py` has the steps, and the Backups page and the setup only say who may use them: an administrator who confirmed it's them, or whoever gave the setup code while there is no account. `BodyLimitMiddleware` asks the same before it takes in a large file. While it is put back, every setup page waits, so that nobody makes an account that is gone a moment later. `closed.js` says that it only looks, or what there is to say about the outcome would go to it and not to the page.
- **Files without an account are set aside.** A backup of them couldn't be put back, since nobody in it runs the server. They may be from a server that only lost its database, so they stay in `before-restore-…`, as with the command.
- The `restore` command does the same while HoardStuff is stopped, for when it doesn't start any more. It leaves the old files in `before-restore-…`.

## Setting up

The steps on a new server (`setup/`) are open until there is an account.

- **The code first.** The steps can reach other machines and decide where everything is kept, so a stranger may not even see them. Whoever gave the code from the log has a signed cookie for a day. The session wouldn't do, since it is in the database that may be about to change.
- **The database's address is a file,** `database_url` in the data folder, because it can't be in the database. The container's own `HOARDSTUFF_DATABASE_URL` goes before it. The file is private like `secret_key`.
- **HoardStuff always starts with SQLite,** and that serves the steps. When another database is chosen, it is checked, brought up to date and given the settings so far, and only then is the file written. Then gunicorn gets a HUP and replaces its workers, which read the settings anew. Its main process must never load them, which is why `worker.py` imports so little (a test checks that). So the container doesn't stop. A process that sees that the file isn't what it uses shows a page that waits.
- **An administrator's password is used once** and is in no file, page or log. The user that HoardStuff makes with it can only use its own database. If anything fails halfway, what was made is taken away again; a name that is taken is refused, so nothing of anyone else's is ever changed.
- A database with something else's tables, or from a newer version, is refused. One with HoardStuff accounts needs a tick.
- **A backup can take the place of the steps after the database,** since it has all that they ask for. The database comes first because that is where it goes. Without that, someone whose server died had to make an account only for the backup to replace it. See "Putting one back".
- **Nothing is on that nobody asked for.** At the first start, `market/beginning.py` writes down that no package, type or feature is on, and the two steps after the server's settings offer them. The second has what goes with the ticked types (`catalog.goes_with`), ticked already, since types without their services fill nothing in. The first passes its ticks on in the address and saves nothing, so HoardStuff starts again only once.
- The language, time zone and clock are filled in from the browser, unless someone chose them already.
- `clock.py` has each person's time zone and clock, and `ClockMiddleware` puts them in place for each request. Work that happens by itself goes by the server's.

## Signing in

- Two-step sign-in is each person's choice, and is on as soon as they have an authenticator app or a passkey (`accounts/two_step.py`). A right password then only starts a ten-minute wait for the second step. The same goes for a password link, so whoever makes one can't use it to skip the second step unnoticed: turning two-step off is a separate action on the People page.
- A server can ask it of everyone or of those who run it (`require_two_step`). `TwoStepMiddleware` then keeps whoever lacks it on the pages where they add it. They can still take it off, since a new phone needs that, and are led back to add it again. A session that came from a service trusted with the second step (`sso_both_steps`) is let through, but only while the server trusts it.
- A passkey is both steps at once, since the server insists that the device checked the person. It belongs to the host name it was made at.
- The first account needs a code from the container's log (`access.setup_code`), because addresses with a new certificate are found and tried within minutes. It comes from the secret key, so every worker has the same one and nothing has to be stored.
- Wrong passwords are counted three ways (`accounts/guesses.py`): for a name from one address, for any name from one address, and for a name from anywhere. The last can't lock someone out where they are signed in already. An IPv6 address counts as its /64 network. While a proxy isn't trusted yet, everyone has its address, so the second count is left out then. The counts have a cache of their own, which lookups can't push them out of.
- Five wrong codes stop further tries for a quarter of an hour, counted per person and not per address. An authenticator code works once.
- Changing how you or someone else signs in, or deleting your account, needs a sign-in, password or passkey from the last quarter of an hour, because sessions last for weeks.
- Each session names a `Device` (`accounts/devices.py`), checked on every request, so deleting the row signs that browser out whether sessions are in the database or Redis. The entry is refreshed at most every five minutes, and the session's 60 days start again then. Changing a password, or choosing one through a link, ends the other devices. The address shown is `REMOTE_ADDR`, and only the person sees it.
- New passkeys are asked for with ML-DSA first, which is post-quantum, and elliptic curves and RSA after it for devices that can't. A device takes the first it knows.
- Passwords are kept with scrypt, which takes 16 MB for each guess. Older hashes (PBKDF2) still work, and are replaced when someone types theirs. Argon2 would do as well, but needs another library.
- Recovery codes are kept as hashes. Authenticator keys are stored as they are: a code can't be checked against a hash, and encrypting them with the secret key would lock everyone out if that key were lost, while it usually sits beside the database anyway.

## Signing in elsewhere

`hoardstuff/sso/` lets people in with an account at a service that speaks OpenID Connect. There is room for one of the household's own and for Google. Both are settings, like everything else about the server, so a container can fix them.

- An `Identity` ties a person to the issuer and the service's fixed number for them, and is only made when that person agrees, signed in to their account here. An address or a username never opens an account: at many services people can change those, and some call every address checked.
- The number is looked up by a hash with the issuer, since MariaDB would take `A1` and `a1` for the same one.
- It is the authorization code flow with PKCE, a state and a nonce, kept in the session and good for one answer. The ID token is fetched from the service and still checked in full. Only signatures with a public key count: a service that signs with the client secret is refused, with a hint about Authentik's signing key.
- A service's word doesn't replace the second step, unless whoever runs the server says that the service does one. Google's never does.
- Coming from a service only counts as "signed in just now", for changing how one signs in, if the service says that the person proved it a moment ago (`auth_time`). Otherwise a browser left open would be enough. Someone with neither a password nor a passkey has nothing better, so for them it counts.
- Going there is a link and not a form, because the page policy keeps forms on this site, and browsers hold redirects after a form to that too. It changes nothing by itself: linking asks first, with a form.
- An address that the service has checked is confirmed for a new account without an email. For an existing account nothing changes.
- What a service says about itself is kept for an hour, and that it is down for half a minute, so that it can't hold up every worker. Trips there are counted per address too.
- No token is kept, so nothing here can use the person's account there.

## Email

Sending is optional, since many homes have no mail server to use. Everything it does can also be done by whoever runs the server, with a link they pass on.

- `User.email` is only ever a confirmed address, and unique, because a password can be reset through it. One that was typed waits in `new_email`. That isn't unique, and nothing on a page says that someone else has it: only whoever opens the link sent there learns that. `addresses.confirm` is the one way from the second to the first.
- Every account that someone signs in with has an address, or a forgotten password always ends at whoever runs the server. A typed one is enough: many servers never send email, and a confirmation that got lost must not lock anyone out. So an account has `email` or `new_email`, and the home page reminds people to confirm.
- `AddressMiddleware` asks people whose account has neither, on the next page they open. A form that was open already still goes through. It doesn't ask for their password, which they may have forgotten. Confirming does ask, or someone at an open browser could add an address of their own and choose a new password through it.
- An address that another service has checked is used only for an account that has none, or typed the same one.
- Links start with the address in Settings, never the request's host. Anyone can ask for someone else's link and send a made-up host along, and the link would lead there.
- Each kind of link has its own token (`accounts/addresses.py`), worked out from the account as it is, so nothing is stored and using one ends it. An hour for a reset, which anyone can ask for, and three days for what someone who runs the server sends. A reset doesn't skip the second step.
- A confirmation only works for whoever is signed in to the account it is for. Otherwise a stranger could type someone's address, and that person's click would tie it to the stranger's account.
- An emailed invitation confirms the address it went to. The same link shown on the People page proves nothing about an address, so it has a token of another kind.
- "Forgot your password?" says the same for every name. The looking up and sending happen in another thread, so the time it takes says nothing either. Requests are counted per address they come from and per person.
- The email that confirms an address has nothing in it that the person typed, or an open sign-up could be used to send strangers a message.
- Templates in `templates/mail` are plain text, with the subject on the first line. `mail.send` is for when someone needs to know whether it worked, and `mail.later` for the rest. An email that fails isn't tried again, and the Email page shows the last problem.
- Emails about loans, requests and groups (`hoardstuff/notices`) only repeat what is in the app, so nothing depends on them. Each `Kind` can be turned off, and a row in `Muted` says that someone did. That way a new kind is on for everyone without filling anything in.
- They do hold names and messages that someone typed, unlike the email that confirms an address. They only go to confirmed addresses of people with an account here, and one person can cause five to another, and a hundred in all, in a quarter of an hour.
- A request goes to everyone who may answer it (`loans.who_answers`), and so does the word that a loan is late. A manager who only may note loans gets neither.
- Each loan keeps the day it was due when a reminder went out (`soon_for`, `late_for`), so a new day brings new reminders and nothing has to be reset. It is noted before the sending: a mail server that is down costs one reminder, and doesn't bring the same one every hour.
- A Google account sends through the Gmail API (`mail/google.py`), not through Google's mail server. The API has a permission to only send, while the mail server wants one to read and delete everything too. Google also calls that one restricted, which makes registering harder.
- Everyone who runs a server makes their own client at Google. One for all of HoardStuff would need its secret in the published source, one fixed address to return to, and Google's approval.
- Connecting is the same trip as signing in with Google (`sso/openid.py`), under another name, so that an answer to one can't be used for the other. Only the lasting token is kept, among the settings, as `kept`: a page never shows it. Another client ID ends it.
- An unknown value for the encryption counts as STARTTLS, and STARTTLS never falls back to none.

## What comes from elsewhere

Any service can be broken into, and anyone can hand someone a file. So nothing from outside is taken for what it should be, however long it has been fine.

- What plugins give passes through `lookup/doubt.py` before it is shown, kept or asked with: results, editions, series, seasons, prices, folders, and each record of a file or an account. A value of the wrong kind counts as missing, texts are cut to what a detail can be, numbers have to fit the database, and an address has to be one on the web, so never `javascript:`. This is in `lookup/__init__.py`, `values.py`, `syncing.py` and `importing.read`, not in the plugins, so that it holds for a plugin of someone else too. A new way to ask a plugin goes through it as well.
- JSON from a service is read with `doubt.loads`, which also takes out what PostgreSQL can't keep (NUL, half a character) and refuses an answer with more than two million values, since those take far more memory than they have letters.
- A service that sends us on (`http.getting`) can only do so to a public https address, so none can have us ask something of a router or another machine at home, and a key never goes along to another server. With someone's account (`plugins/web.py`) redirects aren't followed at all.
- A list in an account comes in pages, and the service says when there are no more. `web.at_most` gives up after 20 minutes or 300 MB, and a sync takes 100,000 things at most, so that one service can't hold up everyone else's.
- An export, a backup and a shop's page have checks of their own: see "Bringing it back", "Putting one back" and `wishes/pages.py`.
- Our own forms may be filled in by a program. `PlainTextMiddleware` refuses NUL anywhere, numbers of rows are read with `asked.number` and `asked.numbers`, which give nothing for one that is too long for SQLite, and `next` only leads to an address of ours.
- `tests/test_hostile_answers.py` puts odd values in every place of an answer, and `tests/test_odd_values.py` asks every address for everything its code reads, with values no page sends.
- What no check can tell: a service that lies in a believable way. One that was taken over can give wrong details, prices and pictures, and change how far someone is and their ratings where they sync both ways. It can't remove things here. Someone's sign-in service can let anyone in as the people who linked it, which is what it is for.

## What one person can use up

A home server has little to spare, so what someone can take is limited, most of all without an account.

- **Requests that never end** would keep everyone out if each had one of the few threads, as gunicorn does it. In `worker.py` a connection waits in the main loop, which costs next to nothing, until its request is whole (up to 1 MB), and also while it is being closed. It gets 20 seconds for that, and more for what is large, at 20 kB a second.
- **What is larger, and an answer that someone takes slowly,** does need a thread. While that waits for the visitor it doesn't count, so another works in its place, up to 24 of them.
- **When there is no room left,** whoever has the most unfinished ones loses the one that waited longest. There is no fixed number for each address: behind a proxy, or with some ways to run Docker, everyone comes from one, and a limit would then lock everybody out. A real visitor is done in a moment, so they are hardly ever the oldest. Behind a trusted proxy, a thread that waits is counted for the visitor's own address, and with IPv6 for their whole network.
- `scripts/test_floods.py` attacks a server of its own in ten ways and says how long a visitor waits meanwhile. What this can't stop is many whole requests, or more traffic than the line takes.
- `BodyLimitMiddleware` refuses more than 1 MB from someone who isn't signed in. Django puts uploads in `/tmp` before a view asks who sent them, and there that is memory. The Compose files also give `/tmp` a size.
- A search looks for 30 words at most, since a public collection can be searched by anyone and SQLite refuses thousands of conditions.
- A zip file is opened with `open_zip` in `plugins/files.py`, which limits its list of contents. Python reads that at once: an export of 4 GB with nothing but a list would take more than 20 GB of memory.
- Python looks for a pattern in a text without letting other threads in, and some patterns take a thousand times as long for a text that is thirty times as long. So whoever looks for one in a title or a line cuts it to a few hundred letters first.
- Pictures are fetched only over https, on its usual port, from public addresses. The name could lead elsewhere a moment later, but then its certificate doesn't fit.

## HTTPS and proxies

`hoardstuff/https` serves https without a second program in the image, and works out who a request is from.

- TLS 1.3 only: browsers have had it since 2020, and its ciphers are all sound. Which keys are agreed on is left to OpenSSL, whose own list starts with X25519MLKEM768 since 3.5 and will follow what is found out later. `tests/test_worker.py` and `scripts/test_image.sh` see to it that this is what a browser gets. Requests to others still go down to TLS 1.2, as not every service and mail server has 1.3. All uses of encryption are listed in `docs/guide/encryption.md`: keep it current.
- Gunicorn serves either http or https. `worker.py` adds https on port 8443 beside http on 8000, which a proxy, the health check and Let's Encrypt need. It reads the certificate again when the file changes, so a new one needs no restart.
- The certificate and key are one file in `/data/tls`, only readable by the app's user, and replaced in one go. They aren't in the database, since a server that shares one has a proxy in front.
- Let's Encrypt checks the name over http (HTTP-01), which works with any domain but needs port 80 open. It is looked after by a job (`hoardstuff/jobs`), and a lock lets one worker at a time do the work. It renews when Let's Encrypt suggests, or after two thirds of the certificate's life, because those lives are getting shorter.
- `FrontDoorMiddleware` runs first and puts the real address in `REMOTE_ADDR`, so nothing else has to know about proxies. It reads `X-Forwarded-For` from the end, for as long as trusted proxies wrote it, and takes the headers away. No proxy is trusted by default, not even private addresses: Docker can make everyone seem to come from one.
- `X-Forwarded-Proto` is also believed for the https address in Settings. Making that up only gets someone cookies that their own browser won't return.
- Over https the session and form cookies have names starting `__Host-`, which browsers accept only over https. So http and https at one name don't get in each other's way, and nobody can plant a session over http.
- There is no strict transport security header (HSTS): it would lock a household out for as long as a certificate is broken. The examples for the internet do send it, from the proxy.
- `examples/internet` has a setup for Traefik, nginx, Caddy and Cloudflare Tunnel that assumes a break-in: the proxy has no Docker socket, HoardStuff opens no port, and `keep-in.sh` stops both from reaching the home network. The rules are in Docker's own `DOCKER-USER` chain, because Docker's ports go around `ufw`. `traefik-you-have` puts HoardStuff on a second network that is its way out, so that the script needn't touch the one Traefik shares with other services. The proxies refuse `/setup`, as a second lock besides the setup code.

## Lookups

`lookup.find(kind, query)` tells barcodes and ISBNs from titles by their check digit, then asks the plugins for that kind in order of their rank and stops at the first with an answer. Films and games have no barcode database of their own, so UPCitemdb names the product and that name is searched for.

- Words can also be split into a title, a maker, a publisher and a year (`lookup.Words`). Each source gets them in its own search language. BoardGameGeek and TMDB can't be asked for a publisher, and BoardGameGeek not for a designer, so Wikidata answers those for games.
- Open Library's search finds a work, not the book in someone's hand, so `lookup.editions` lists the work's editions. The first 500 are looked through.
- A video game in a collection is a copy for one platform. IGDB and Wikidata describe a game once for all of them, so a result that came out for several offers them to pick from (`Candidate.on`), and the platform goes into `source_id` so that a refresh keeps that platform's year. A scanned copy gets its platform from the shop's title. `lookup/platforms.py` has the one name each platform goes by here.
- IGDB takes a client id and secret, which `connections.login` gives together, and trades them for a token that is kept in the cache. It accepts only such app tokens, so nobody can sign in with a code there, and a secret of ours can't be shipped with HoardStuff.
- A comic's barcode is 12 digits for the series and 2 or 5 more, printed beside it, for the issue, cover and printing. Only together do they name one comic, so `identifiers.parse` keeps all of them. A book's small barcode is its price and is dropped. With the 12 alone, Metron offers the series' issues to pick from, and nothing is added by itself.
- A comic in a collection is one cover of one issue, as an edition is for a book. Metron's variants are offered like editions, and the chosen one goes into `source_id` after an @, as a game's platform does. A series is named with the year it began (`lookup/comics.py`), since publishers start again at number 1 under the same name.
- Shops don't list single issues, so UPCitemdb isn't asked about comics.
- LEGO sets come from the lists Rebrickable publishes each day for anyone to use, searched here. That needs no key, and nobody is told what someone looks for. Brickset comes first for whoever has a key.
- **Cards** are known by one source for each game. A plugin that says which game it knows in `only` is asked together with the others, instead of only the first that answers, and results are mixed. A card's `maker` is its game, its set is the `series` and its number the `series_number`, so printings of one card are editions of one work and a set is a series. What tells copies apart includes the finish and the grade (`copies.TELLING`).
- A card in front of the camera is found by its picture: see below, "Cards by their picture".
- Yu-Gi-Oh! results show no picture until one is added, since YGOPRODeck asks not to load pictures straight from its site.
- Sports cards, coins and stamps are typed in. Numista lets nobody store or share its details outside one person's private project, CardSight AI only allows a short cache, SportsCardsPro wants a commercial licence for use in an app, and Colnect approves each application. Prices are another matter: see Numista there. `CollectionType.BY_HAND` has their lookup values, which say what fields a list fills.
- Answers are kept for a day, and each source's pace limit is respected.
- Results are signed before they go to the browser, so what comes back to be saved is something the server really found.
- Covers are only fetched from public https addresses, checked again at each redirect, and re-encoded before they are stored.
- `lookup.again` asks a source for its own record of a thing it found before. A job does that for each thing every 30 days, or as Settings says, a few at a time and the longest unchecked first. UPCitemdb is left out: it only has shop names, and allows 100 requests a day.
- **Keys and accounts** (`hoardstuff/connections/`) have one place each. A lookup key is the server's, for everyone. A `personal` one is each person's, because the service wants that, and an account with someone's own lists is too. A request uses the personal keys of whoever makes it, a refresh those of the collection's owner. People and families could once hold any key, and the nearest one counted. That showed three boxes for one key, and nobody could tell whether another was already filled in. Keys from then still work for whoever had them while the server has none (`connections.earlier`): nobody loses anything, and nobody's own key serves others unless they say so.
- **The pages about sources** (`connections/sources.py`) list every plugin that finds details or prices, under the built-in type it is for, or under Several types, and say whether it is on for whoever looks. It is one page: administrators have the server's boxes on it, and everyone those for personal keys. What needs no key is there too. Choosing a type is a link, so it works without JavaScript, and Save then only touches the keys on the page. Each key links to its steps in the guide.
- The sources are [services](https://github.com/raetha/hoardstuff-marketplace/blob/dev/docs/services.md), so anyone can add one. A service's `rank` says when it is asked, and an unexpected failure in one is logged and shown as a source that couldn't answer. `lookup/` decides what to ask and keeps the requests; it never names a source.


### Cards by their picture

Cards have no barcode, so the camera looks at the card itself. That is the plugin `card-scanning` in the marketplace's repository: its [docs/card-scanning.md](https://github.com/raetha/hoardstuff-marketplace/blob/dev/docs/card-scanning.md) says how a card is recognized, how its printings are told apart, how well that does, and what it can't tell. A plugin for other things works the same way. HoardStuff has the parts that any of them needs:

- **The camera** (`static/scan.js`) reads barcodes, and asks the plugin about every look that shows none. The plugin's scripts are on the page before it, when the package of the type names the plugin (`CollectionType.camera`). They get the video and a few things to call, and give back what the server finds the thing by. A plugin's scripts come from an address with a fingerprint in it (`plugins/pages.file`), and the page policy treats them as our own: they can't talk to another server. They can load pictures from one, as covers are, so a script that means harm could still tell one something in the address of a picture. That is why whoever installs a plugin reads that it sees what the camera sees, and why scripts are read before a plugin is signed.
- **No picture leaves the phone.** Only fingerprints do, and `/scan/seen/<plugin>/` (`inventory/by_camera.py`) answers whether it is clear what they are of.
- **The list** of what there is to recognize is made once for everyone. `plugins/fetched.py` gets it, only on a server where someone has a collection that the plugin is for, checks it by letting the plugin read it, and keeps it in `/data/fetched`, which isn't in backups. Its name has the plugin's address for it in it, so a plugin that needs a list in another form never gets the old one. The plugin makes a `Recognizer` of it (`plugins/recognizing.py`), which stays in memory once someone scans.
- **The sources say the rest.** The plugin only knows numbers. `lookup/by_picture.py` asks the sources for those, adds the printings that a photo can't tell apart (`look_alikes`), and takes from the page only an order for what it found itself. A printing that someone has goes first (`looking_up.own_first`), so a duplicate takes one tap.
- **All before the list shows**, so that nothing moves afterwards.
- **The text reader** for small print is Tesseract, 7 MB from the server itself. It is part of HoardStuff, since a plugin can't bring programs like that, and is offered to every plugin of the camera.
- **Making the list** is `scripts/card_pictures.py` here, with the plugin's own code for the fingerprints, because it goes through the sources.

What only some games have, such as the star on foils, is in the package of the game (`SmallPrint` in `card_games/base.py`). The page gets it with the printings, so the scripts know no game by name.

## Scanning

`static/scan.js` reads barcodes on the phone itself with [zxing-wasm](https://github.com/Sec-ant/zxing-wasm), kept in `static/vendor/`. The browsers' own barcode reader is missing from Safari and Firefox, so every phone uses the same one. Browsers only give a page the live camera over https or at localhost; elsewhere the button asks for a photo, which works everywhere. A barcode counts once it is read the same twice in a row, and then goes through the search box like a typed one. For comics the reader also reads the small barcode, and waits two seconds for it before it settles for the big one. Only the pages that scan may run WebAssembly (`may_scan` in `inventory/looking_up.py`). That is why the button at the top of every page leads to a page of its own, `/scan/`, instead of opening the camera where you are. It answers from what is here, without asking a source, so that it is quick in a shop.

### Scanning anything

`/scan/add/` (`inventory/scanning_views.py`) takes a thing of any type and finds the collection for it. `lookup/everywhere.py` works out what a barcode is on, in the order that costs least:

- **What someone has already** is looked for here first, without asking anyone.
- **The number itself** tells books (978 and 979) and comics (the small barcode). A graphic novel is told from a novel by what its source says it is about, and only where someone keeps comics.
- **Sources that know barcodes** (the feature `barcodes`, such as for music) are next.
- **A shop's words for it** come last, because UPCitemdb answers 100 questions a day. Each type's package says how shops class it (`sold_as`): the category counts for more than the title, since a film or a game can have LEGO in its name. When the two disagree, both count, and someone is asked.

A thing is only added without a question when `everywhere.clear` knows the one it is, one collection fits, and nobody would have it twice. A name found through a shop has to be the same as the result's, and the only one: shops know no better. So a wrong guess is rare, and every one has **Undo** in the list below. Something that no type is for never goes in a collection for any product by itself, or everything unknown would end up there.

Opening the page with `?q=` only looks. That is how the other pages lead to it with a barcode that is scanned already, and how nothing is added by following a link.

**A thing without a barcode** is shown to the plugin that finds keywords in pictures, if that is on and its model is here. Keywords say what is *in* a picture, and a painting of a chair has a chair in it, so the plugin has a second list: what the thing itself is (`Sight.things`, `seeing/naming.py`). Each type's package says which of those it is for (`looks_like`). It names up to three, and never adds anything by itself: a photo has no title. This takes the model's half that looks, which is there already, so it costs no second download. It runs in the request, one at a time, in 0.2 to 2 seconds depending on the model. The camera's picture is only sent when someone presses the button for it, and the page says so.

**What is missing for it.** `catalog.missing_for` looks for types that are turned off here, and for those in the marketplace's list, which has `sold_as` and `looks_like` of each (`releasing.py`). That list is fetched once a day anyway, so nobody is asked about a scan. An administrator goes to the type's page in the marketplace and comes back to the scan (`waiting.back_to`).

**What can't be added yet waits** as a `Scan` (`hoardstuff/scans`), with its barcode or photo and the type that it needs. It is a list of its own and not a collection of a made-up type: a thing in the wrong type would have to be moved to another later, with other fields, and would count in statistics until then. Anyone but an administrator can ask for the type. That shows on the home page of everyone who runs the server until they add it or say not now, and as an email to those who want it, since not every server sends any. Once the type is there, the home page of whoever asked says so. A photo is a `Scan` from the moment it is taken, and goes after a day if nobody kept it. None of this is in an export.

## On a phone

`hoardstuff/phone` makes the site installable and keeps a copy for when there is no connection.

- **Only looking, never changing.** Changes made offline have to be merged later, which is work for an app of its own (`docs/backlog.md`).
- **Off until someone asks**, on each device, since the copy can be read by whoever can open that browser. It isn't encrypted: the key would lie beside it. So it holds only what everyone who can open a collection sees, even when its owner may see more.
- **No service worker without a copy.** `keep.js` registers `worker.js` when a copy is made and removes it with the copy. So it can't get in the way of anyone who doesn't use it.
- The worker answers only when the server can't be reached. A home address asked from elsewhere stays silent for minutes, so after 2.5 seconds the worker asks `/health/`, and shows the copy if that doesn't answer in another 2.5. A page that is merely slow is waited for. A proxy's 502 to 504 and Cloudflare's 520 to 530 count as unreachable.
- **Forgetting.** Whenever a request ends signed out, `DeviceMiddleware` sends `Clear-Site-Data`. As a second way, any page for someone who isn't signed in makes `keep.js` delete the copy. A device that was signed out from elsewhere can't know until it reaches the server, where the copy's address answers 401. One that hasn't reached it for 30 days deletes the copy when it is opened. A phone that never comes online and never opens HoardStuff keeps its copy, which is why so little is in it.
- The copy is updated at most once an hour, by whichever page is open.

## Work that happens by itself

A function decorated with `@jobs.every(minutes=…)` runs in a thread of the web process, which looks for work once a minute. That needs no second process to start, watch and stop, and it shares the memory that paces outside requests. With several workers, the database lets one of them take each job.

The jobs of plugins come along through `jobs.MORE`, each with a name that starts with the plugin's.

`jobs.soon(work, …)` does something right after the page that asked for it, in one more thread and one thing at a time, so a small machine still answers pages meanwhile. A restart forgets what was waiting.

- **Adding uses it.** A thing goes on the shelf with what the search said. Its last details, which a source only gives for one thing at a time, and its cover come after that (`importing/filling.py`). The result that was picked is noted in `Unfilled`, so a job does it when the server stops halfway.
- What fails is tried again after one, two, three and four hours. The thing's page says so, and has buttons to try now or to leave it. After five times it waits for someone. A source that says there is no cover hasn't failed.
- What someone changed in the meantime is their own word, and stays.
- Wishes work the same way, but note on themselves what is still to come (`wishes/arriving.py`), since `Unfilled` is about items. After five times nobody tries again, and the wish keeps its drawn cover.
- A cover's files are written before the database is changed (`covers.stored`), because making them can take a small machine a second, and on SQLite everyone who changes something would wait for that.

## Other services

Every service to look things up at, import from or sync with is a package in the marketplace's `services/`: a `service.json` that says what it is for, what it does and which websites it asks, and its code, a class made from `Plugin` (`hoardstuff/plugins/base.py`). Ours and other people's are the same kind. [services.md](https://github.com/raetha/hoardstuff-marketplace/blob/dev/docs/services.md) is the guide, and [integrations.md](integrations.md) lists what each service allows.

- **A service is kept to what its package says,** since that is what people see before they install it. It asks only the websites it names (`lookup/limits.py`), also when it hands an address to our own code. Its code is checked like that of other plugins (`packages/code.py`), with an interface of its own. It gets only the keys and accounts of the classes in its own package (`Plugin._its_own`). `plugins/loading.py` compares the rest when it starts, and leaves out one that differs, or fails, without stopping others.
- Pictures aren't kept to those websites: `covers.py` fetches them, from public addresses only, and re-encodes them.
- A `.py` file in the folder `/plugins` is a service that nobody checked, for whoever makes one or needs one only for themselves.
- Services only turn what a site has into records and back. They never touch the database, so who may see and change what is decided in one place, and a file can be shown before anything is saved.
- A record keeps facts about the thing apart from what one person made of it: reading status, dates, progress, rating and review.
- `importing/saving.py` puts records into a collection. A thing already there is recognised by its number at that service (`OutsideId`), then its barcode, then its title and maker, and each one answers for one record, so two copies stay two. Someone else's copy doesn't answer for one that the list says they own. What a file says counts as the person's own word, so no lookup replaces it.
- Tags in a file become lists of whoever brings it in, if they want that.
- What one person made of a thing is a `Personal` row for that person and that thing. Nobody else ever sees it, not even who owns the thing, and anyone who can see the thing may keep one.
- Uploaded files wait in the data folder until someone has chosen, and at most a day.
- Things from a list are looked up afterwards, a few a minute (`importing/filling.py`). A match by title alone doesn't say which edition it is, so for books and music only the cover and what holds for every edition is taken from it.
- Syncing (`tracking/syncing.py`) keeps what both sides said the last time, so it can tell which one changed. When both did, what was said here stands. A first sync takes the service's word, since someone kept it there until now. New tokens are saved before they are used, because the ones before often work only once.
- A service can know less than we do. One with `whole_stars` rounds a rating, and one that doesn't `says_all` has no way to say "halfway" or "read, but no idea when". What comes back is compared with what such a service could have said, so its silence never clears anything here.
- A series is one thing at a service, and here one for each set of its seasons. `tracking/series.py` matches the two and works out how far someone is with each set. That is kept in `OutsideId.synced` with the version of the series it came from, so a service is only asked again once someone watched more, and nothing is kept about series that nobody has here.
- An account is linked once per person (`Link`), and each collection is synced or not (`Synced`), since a service's list rarely matches everything someone has. While no collection syncs, the service is asked nothing. One collection of a link gets what is new, so nothing is added twice. What stands in a collection that syncs with nothing isn't added either, but one kept for another service may overlap. A service with collections of its own, such as Discogs with its folders, fills in `folders`: the account is still linked once, and each collection syncs with one folder or with all of them (`Synced.folder`). One collection for each folder gets what is new, and one for everything gets what no other takes. Only where something is added follows the folders. Moving it later, on either side, moves nothing on the other.
- What is brought in once is a `Synced` like any other until it worked. Then `done_at` is filled in, and `Link.active` leaves it out: the collection counts as one that syncs with nothing. The row stays, so that the page can say when it was. New links start with nothing being changed at the service, since that is the choice nobody regrets.
- Only the person who linked an account learns that a collection syncs: `accounts.signs` puts the icons on a page for whoever is looking, and a public page never asks it.
- Someone else's plugin is code that runs inside HoardStuff and can do all it can. So only whoever runs the server can add one, as a file in a folder that they mount. There is no button for it, and it isn't in the data folder, where a fault that lets someone write a file would then also let them run it.
- A plugin that doesn't load is left out, and the rest still work.

- OAuth 1.0a (`SecretSignIn`) wants a secret of the app, and one in our source would be for all to read. So for Discogs whoever runs the server registers an application there. Without one, people enter a personal token. Discogs sends the browser back to `linked/back/`, which works for a server that it can't reach itself, and which only finishes the sign-in that this browser's session started. If it refuses our address, it is asked again without one, and shows a code to bring back.
- Rebrickable and Brickset only give a token to a program that sends someone's username and password. Such a plugin fills in `log_in`, which gets them once and returns what to keep, so the password is in no table, no address and no log. The key they also want can be the server's (`Plugin.server_key`): then what is kept has no key in it, and a new one for the server counts for everyone at once. Rebrickable then wants the token in the address: `ask` takes `hide` to keep it out of the log.
- A LEGO set is matched by its number (`saving.lego_number`), never by name alone: several are called Millennium Falcon.
- Facts from Discogs are CC0. Its pictures and what is in someone's collection aren't, and may not be used commercially. So a release's cover comes from the Cover Art Archive, through MusicBrainz' link to the same release, and no picture of Discogs is kept.

## The API

`hoardstuff/api` lets other programs in, at `/api/v1/`: a phone app later, Home Assistant, or someone's own script. [The guide](guide/api.md) says how to use it.

- **It is a second way in to the same rooms.** Collections and things come from `inventory/access.py`, and `telling.py` takes away what someone may not know with the modules that the pages use, in the same order: places, private details, values, loans. No rule about who sees what is written down in `api/`.
- **No framework.** What a thing has is up to its collection, and most of the rules are in code that the pages have already. A library that makes an API from the tables would know neither. What we need of one, reading a request and describing the answers, is in `doors.py` and `describing.py`.
- **One place says it all.** Each address is a function with `@door` above it, which has its shape and a description. The OpenAPI description, the page on the website and the tests come from that. The tests hold every answer against its shape, and fail for a part that isn't described.
- **For types that nobody knows yet.** A collection says which fields its things have, and their kinds. A thing has them under `details`, by the same names as in an export. What plugins keep (`Bundle`, `Inside`) is there without the plugin doing anything.
- **Words are given as they are kept,** in English, with what people read beside them (`label`). So a program can compare them, whatever language someone has.
- **A mistake is an error.** A filter that doesn't exist, left out without a word, would give a program everything.

**Changing things** goes through the same actions as the pages ("What people do"), so the API has no rules of its own for it. What it adds is for programs that can't look at a page:

- **`was`** has what a program last saw in the parts it changes. If one is different by now, nothing is saved and it hears what is there. That goes part by part: two people who change the title and the place of one thing don't get in each other's way. A version of the whole thing (`If-Match`) would refuse the second.
- **`Idempotency-Key`** makes sure that what is sent twice is done once (`once.py`). The key is saved in the same transaction as what was made, so there is never one without the other, and another request with the same key waits for that. Nothing is kept of what went wrong.
- **A part that doesn't exist is an error,** also one that this very thing can't have. Nobody should think that something was saved when it wasn't.
- **Every change says how to undo it,** except what can't be undone on the pages either, such as deleting a list. Then `change` is null.
- **Another service is asked first,** before the transaction that saves (`asks_first` in `doors.py`), such as a shop for its price. On SQLite nobody else could save anything meanwhile.

**Looking things up** (`looking_up.py`) gives what the sources said, signed as on the pages (`Candidate.signed`). Adding takes that text and nothing else, so a program can't pass off a title or an address of a picture as a source's word, and a server is never sent to an address that a program made up. A program that knows better adds the thing by hand, with its own details.

**What plugins add** comes from `plugins/parts.py`, in `plugins` of a thing and of the summary. The API says nothing about what is in there, and nothing of it is part of a thing's `version`: it can change with the day, or when a plugin has found something out, and a program with a copy would then fetch everything again. What the jobs of plugins found out is not listed by itself anywhere.

**Getting in.** A token stands for one person. It can be for looking only, can have a last day, and never opens what has to do with accounts, sharing or the server's settings, so a lost one can't be used to get more.

- Only a SHA-256 of it is kept. That is enough for 256 random bits, where a password needs something slow. It starts with `hoard_`, so that people and programs that look for lost secrets recognize it.
- It only works in a header: an address ends up in logs. It only works at `/api/`, and a browser's session never works there. So no other website can have someone's browser ask something, and nothing there needs protection against forged forms.
- It goes on after a password is changed, since whoever changes one seldom means all their programs. The account page lists them, an email says when one is made, and making one asks for the password or passkey again.
- A server that asks for two-step sign-in lets in nobody's token who hasn't set that up. A backup that is put back leaves tokens out, since one that was removed since would work again.
- An app that people sign in to gets its token with OAuth 2.0 (`oauth.py`), as RFC 9700 and RFC 8252 advise: a code with PKCE, and no secret, which an app can't keep. What a token may do stays the same either way.

**Letting an app in** is the same trip on every server, without anyone setting something up first.

- **No list of apps.** Every server is somewhere else, so an app can't be known to it. It registers by itself (RFC 7591), and its `client_id` is what it said, signed. So nothing is kept for an app that nobody lets in, and nobody can fill the disk with them.
- **An app can call itself anything,** and no server can check that. So the page that asks says where the answer goes, and that address has to be one that the app registered, letter for letter (but for the port on the same machine). An address with a scheme of the app itself needs a dot in it, as RFC 8252 has it, so that it can't be `javascript:`.
- **The page is a page of HoardStuff,** so passkeys, a second step and signing in elsewhere work there by themselves. It asks for the password again after a while, like making a token does. The browser may go to the app's address from there and nowhere else (`form-action`).
- **A code works once,** for 5 minutes. A second time takes the token away too, since nobody can tell who of the two stole it.
- **Tokens last an hour,** and a refresh token works once. An old one that comes back means that someone has a copy, and locks the app out. But on a phone the answer with the new one gets lost now and then. So the old one goes on working until the new token was used for something (`Grant.arrived`).
- **An app that nobody uses for 180 days** has to ask again.

**A program with a copy** has to learn what changed, what went, and what it may not know any more. Dates of changes can't tell: many things are changed at once without one, and a collection that is no longer shared changes nothing on its things. So each thing has a `version`, a hash of all that this person is told about it, and `/collections/<number>/versions` lists them. For 10,000 things that takes 2.4 seconds the first time and 6 ms until something changes ("What is kept in memory").

`/api/v1/` changes its number only for what would break a program. Adding something doesn't.

## Export

`exporting/gather.py` puts what one person can see of some collections into one document, and `exporting/formats.py` writes it. JSON and YAML are that document. CSV and XLSX are a table made from it, so no format can show something that another holds back.

- It goes through `details.fields_of`, so a new field is exported by itself. A new column on `Item` has to be exported or listed as left out: a test fails until it is.
- Places come from `places.Places` for whoever asks. History and what the source says are only for those who can change the thing, as on its page. What people make of a thing (`tracking.Personal`) is only ever that of whoever asks.
- `Export(mine=True)` holds only what belongs to whoever asks, from every collection they see, so each person in a group can leave with complete records of their own.
- No standard file format exists for lists of things people own. What comes closest is the vocabulary of [schema.org](https://schema.org/), which has books, films, music and games. So JSON and YAML are JSON-LD: `exporting/linked.py` says which of our names are schema.org's, and the rest get an address of their own. For books, the CSV file that Goodreads writes is what other trackers read, so that is a format too.
- `Export(whole=True)` also takes what isn't in any collection: all lists, wish lists and places. Gifts that others marked are left out without a word.
- `plugins/our_export.py` reads an export as one more list, for a collection of another type. Any other way in leads to the pages below.
- `format_version` in the file goes up when something in it changes its name or meaning.
- Column headings are ones that the spreadsheet import knows, so an exported CSV file can be read back.
- A zip file is sent while it is being made, since pictures of a large collection fit neither in memory nor in the container's `/tmp`, which is memory too.

### Bringing it back

`importing/restoring.py` puts an export back with all that is in it. `tests/test_restoring.py` fills every table that people put things in, exports, wipes, brings back and compares, and fails for a table or column that nobody has thought of. So whatever is added to a thing has to go in `gather.py` and come back in `restoring.py`, or be named there with why not.

- **It can be cut off.** Pictures take a while, so it runs in a thread, with how far it is in `Restoring`. Each thing is saved by itself, and a job starts over what a restart cut off. That works because it can run twice.
- **It can run twice** because a thing that comes back keeps the moment it was added. By that and its title it is recognised on any server. Only what isn't found that way is compared as in any other list (`saving.Known`), so of two copies that are alike, a deleted one comes back and the other isn't taken for it.
- **What is here wins.** A thing that is here gets what it lacks, and loans, pictures and files it doesn't have. Its history only comes along when it has none.
- **Anyone can write such a file.** `importing/reading.py` gives a value only if it is what it should be, web addresses only if they are that, and never a path out of the zip file. Pictures and files go through the same checks as uploads, so they are saved anew. Names of people only count where the person could pick them by hand: a collection's owner and managers can say whose a thing is, others only that it is theirs.
- **Other people's word doesn't come back.** What someone else added to a list becomes the word of whoever brings it back, so it shows only to those they may show it to.
- **Sharing by name is asked first,** since another server's Sam may be someone else. A place that belonged to a family the person isn't in becomes theirs alone, never another family's.
- **Settings only fill what is still as it was at first,** so a theme someone picked here stays. A collection on the home page goes by its place in the file, since its number is another one here.
- **An upload can be 4 GB,** more than fits in the container's `/tmp`. So `receiving.py` writes it straight to `data/media/imports`, which backups leave out, and stops while there is still room on the disk.

## Look

Controls are plain and the same everywhere: ink, paper, and one strong colour for the main action, which is lime in HoardStuff's own theme. Collections bring the colour. Spine width comes from page count, height from format, and colour from the cover, or from the title when there is none. A thing without a picture gets a drawn cover, so a shelf never looks unfinished. A picture of a real spine lies over the drawn one: it has the height of its kind, so the row stays even, and the width of its picture between 22 and 92 pixels. The drawn one shows until it has loaded, and in high contrast. Digital copies are a dashed outline: there, but not there.

**Views.** A type's shape says whether its things have a spine. Those that are `flat` (`inventory/features.py`) have none, and show their front where a spine would be. A type says how it opens (`view`, or else what its shape suits) and a collection can say otherwise. Every other shelf goes by that too: `_stands.html` gives a thing its spine where its collection opens as a shelf, and its front everywhere else. Home, lists, series and what else someone made all use it, and only the Shelf view of a collection shows spines whatever it opens with. The last view someone picked is kept in their session for each collection, since what suits books says nothing about coins.

**Sections** are the level between a collection and its things, for collections of thousands: cards by game, coins by country. A field says it (`maker`, `series` or `data.` and a key), on the type or the collection. One collection for each game was the other way to do this. It would have made people choose before they add anything, and move cards afterwards. The first page of a collection shows them only when there are two or more, and any filter or search goes past them. Everyone who opens a collection sees its sections, also on a public link, so a private field never is one. They are counted in one pass over the collection and kept in memory until something changes. A page of a binder of 6,000 cards took 0.1 to 0.2 seconds where this was built.

**Art and jewelry** are filled in by hand. Their fields follow [Object ID](https://icom.museum/en/resources/standards-guidelines/objectid/), the short list museums, police and insurers use to describe an object: kind, materials, measurements, marks, subject, period, maker and a description. Sizes are text, since people measure in centimetres or inches and a sculpture has three of them. The kind is in `format`, as for board games. `copies.title_tells` keeps their titles from joining things: a name like "pearl earrings" or "Untitled" says nothing about being the same one. **Furniture** is much the same, with what its owner needs later: a model, an article number and the end of its warranty. Its `lookup` is a name of its own, so it needed no change to the database. Keywords found in pictures by a program never go in these fields.

**Sets of cards** can have hundreds of cards, so the Sets view fetches the first of each and pages by set. Other series are short, and are shown whole.

**Cases** (films, games, CDs) come in fixed sizes, by format and platform (`looks.CASES`). The photo of a spine fits itself to that, unless it is more than 1.6 times too wide or too narrow and so shows something else, such as a box set.

**Marks of consoles and computers** are our own drawings of the kind of machine, with a colour and a short name that says which one it is. The reasons are in [integrations.md](integrations.md#consoles-and-computers).

The List view shows a few fields of each type, not all of them: a table that needs scrolling sideways is no quicker than opening things. The type names them with `column` on the field, and `inventory/columns.py` reads them, for collections and for lists of one type. A list with several types shows only what every thing has. Sorting stays with title, maker, year and newest, since values inside JSON have no index.

A theme is 18 colours, each for light and for dark. HoardStuff's own and high contrast are blocks in `app.css`, so they are always there. The others are packages (`themes/` in the marketplace), and come as a `style` attribute, as a server's own colours do: only for who uses them, so any number can be installed. `data-mode` on the page says which of the two, and without it the device does. Nothing else in the stylesheet names a colour that words stand on, so a theme needs nothing else, and the check of packages measures whether it can be read. Someone whose theme was removed sees HoardStuff's, and has theirs again when it is back. High contrast also takes the paint from walls and spines and leaves a stripe of it.

A server's own colours are three per mode, chosen by whoever runs it. `siteconfig/branding.py` works out the others and moves each until it has the contrast that WCAG asks for, since nobody checks a colour picker for that. They go in a `style` attribute, because the page policy forbids `<style>`. They replace the themes except high contrast, for people who can't read them: `theme_choices` and `look` are where that is decided. Logos are drawn again as PNG like any uploaded picture. SVG is refused, because it can hold scripts.

## Popups

A short task opens over the page it was started from, so that the page behind keeps its place: checking a result before it is added, lending something, changing a wish. `static/popup.js` is the only popup there is, and its first lines say how a link or form asks for it (`data-popup`, `data-quick`).

- **Every popup is a page.** The link leads to it without scripts, in a new tab and in the demo. With `X-Popup` in the request, `base.html` leaves out everything around it, and most pages need nothing else. Those that are a search with everything around it have a smaller template (`item_find_popup.html`).
- **The end of a task is a redirect**, as for any form. `popups.py` gives the script its address and the message instead, so that the page it leads to isn't made for nothing. `popups.says` tells more than the message, such as the new spine. `popups.onward` marks a redirect to a next step.
- **Nothing moves.** On results, the button says "Added" in the same width, and what there is to say lies over the page. Elsewhere the page behind is loaded again at the same spot, since a change can show in many places on it.
- One popup can open over another, such as the form over the editions. Escape and Back close the upper one, and first warn when something was typed.
- Long work stays on pages of its own: editing a thing, settings, imports.

## Languages

Someone sees the language they picked, or else the server's. The browser's own preference isn't used: the server's setting would then do nothing for most people, and a household would get different pages without anyone having chosen that. English text is the key to its translations, so the pages stay readable in the code, and a missing translation is English and not a blank. Compiled files aren't kept in the repository, where they would be in the way of every merge.

The names, labels and choices of the built-in types are kept in English in the database, because things are compared, filtered and synced by them, and two people who share a collection may read different languages. `inventory/wording.py` translates them when they are shown. A name or choice that someone made up isn't in its list, so it stays as they wrote it, even when it happens to be a word in the translations.

Packages bring their own translations, and HoardStuff must be able to take in one it has never seen:

- **One file for each language, in the form that translators know.** `locale/de.po` has all that a package says: its description, and the code, pages and scripts of a plugin. `packages/po.py` reads and checks it without compiling, so a package holds only what someone can read. `packages/texts.py` finds what there is to translate, and writes the files. A new part of a description that people read goes in `words_of` there.
- **A translation can't break or change a page.** It has to have the same values and the same tags as the English, and the check refuses it otherwise. That is done when a package is made, released, uploaded and loaded.
- **A package's own words come first, then HoardStuff's.** So a plugin can use “Save” without translating it, and can call it something else without changing it for others. `plugins/speaking.py` does it: what a plugin or a service imports as `_` from `hoardstuff.plugins` belongs to its package, and its pages are filled in with its words before ours. What HoardStuff puts in such a page, such as a shelf, is in HoardStuff's own words again (`speaking.ours`).
- **A word is asked for with its type.** `said("Set", type)` looks in the package of that type and its subtypes, then in ours, then in others'. So no package changes what another one is called.
- **Scripts share one list.** `/words/de.js` has the texts of the plugins' scripts too. Where two say the same, HoardStuff's translation counts.
- **Only HoardStuff's own translation makes a language one to pick.** A package with more languages than that is fine, and they wait. Most of a page would be English otherwise.

## Accessibility

The aim is WCAG 2.2, level AA. What needs keeping in mind:

- Filters apply by themselves with a mouse or finger, but not with the keyboard, where each press of an arrow is a change. The form's button (`data-go`) shows then.
- The focus ring is a light and a dark line, so one shows on every wall.
- A spine's or cover's colour comes from its picture, so `colors.text_on` picks the words' colour, and falls back to black when neither ink nor white is strong enough.
- A popup is the browser's own `<dialog>`, which keeps the focus in it and gives it back. It opens with the focus on its heading, and what is said over the page is a `status` that screen readers read out.
- Text sizes and the widths where the layout changes follow the text size set in the browser (`rem` and `em`), so a page with large text gets the layout of a narrow screen. Only letters drawn on a cover or spine keep their size in pixels.
- A row that is changed in a list stays where it was on the screen, and its button keeps the focus, when the page comes back with the row's address (`app.js`).
- A shelf, grid or album is a list. What its spines and covers are called comes from `Item.spine_words` and `cover_words`: the words that are seen, in their order, then what tells it from others with the same title. The same words are its tooltip, so `aria-description=""` keeps them from being read twice.
- **What is said:** `speak(text)` in `app.js` reads something out that the eye gets from the page itself. It has one place for that, which is always there, since a screen reader doesn't notice text in a place that was hidden until then. What was there when the page loaded isn't noticed either, so `app.js` reads out `.notes`, a form's own errors and what has `data-heard`. `role="alert"` is noticed by itself.
- **Results** aren't read out in full: how many there are, and the first.
- **Waiting:** a page that waits for the server has `data-fresh`, with the seconds, on the part that changes. `app.js` looks for a new one and puts in only that part. The page only loads itself again without scripts (`<noscript>`), since a screen reader starts over at each load.
- **Focus** never gets lost: when what was pressed goes away, the focus goes to what comes next or to where one goes on. After a filter by keyboard it is on that filter again.
- A table has a name, and each row a heading (`<th scope="row" class="what">`). A field's help and its error are tied to it (`aria-describedby`). Several buttons with the same words have a name of their own each, or are in a group with a name.
- Signs that only the eye needs, such as the arrow of a sorted column, have an empty text for screen readers (`content: "↓" / ""`).
- `scripts/check_pages.js` finds most of what breaks these rules, and `tests/test_screen_readers.py` some.
- The name of a button for screen readers holds the words that are on it, first where that reads well, so that someone can say them to press it.
- Columns in a chart with many years are narrower than a finger. The table under it has the same links.

## Towards hoardstuff.com

Already in place: every page checks access per collection, sign-up is a setting, storage goes through Django's interface (so covers can move to object storage), and several workers can share Redis. Still needed, in `docs/backlog.md`: finding people without listing everyone, types that aren't visible to the whole server, limits per account, and commercial terms with TMDB, BoardGameGeek and IGDB, whose free access is for non-commercial use, and with Discogs for syncing.
