# Other services

Services HoardStuff could bring lists in from or stay in step with, by what they are for. What people should know to choose one is in [the guide](guide/comparing.md). This page doubles as the backlog for them, so add a line for any that are missing. Each becomes a [service](https://github.com/raetha/hoardstuff-marketplace/blob/dev/docs/services.md) in the marketplace. Checked on 2026-12-23.

- **Bring in** is a file or an API. **Stay in step** needs an API that the service lets others use, and belongs to one person, not to the server.
- *Raetha uses it* puts a service first. *Reads its file* means that its list can be [brought in](guide/importing.md) now. *Not checked* means that nobody has looked at what it allows.

## Rules for every service

- **Signing in:** OAuth or another modern way wherever a service has one, with a short code to enter there. Nobody but whoever runs the server ever registers an app or gets a key, unless a service leaves no other way. Sending people back from the service, as larger sites do, needs every server's address registered there beforehand. Only Discogs takes the address along with the question, so only there people come back by themselves. A key only when there is nothing better. Someone's password only when a service gives its token for nothing else, as Rebrickable and Brickset do: it is then used once and never kept.
- **What someone owns stays what they own.** Many services also track what people watched, read or played without having it. Syncing with those sends what is owned, and takes back only what happened to those same things. It never adds a thing here.

## Books

| Service | Bring in | Stay in step | Status |
| --- | --- | --- | --- |
| **Goodreads** | CSV | No, see [below](#goodreads) | Raetha uses it. Reads its file |
| **Hardcover** | API | Both ways, with progress | Raetha chose it for syncing. Plugin written, not yet tried with a real account. Signs in with a code: HoardStuff is registered there |
| **StoryGraph** | CSV | No. An API is [marked long-term](https://roadmap.thestorygraph.com/features/posts/an-api) | Reads its file |
| **LibraryThing** | Tab-separated file | No. Its [API](https://www.librarything.it/developer/documentation/bookjson) is for showing books in a browser | Read as any spreadsheet |
| **Open Library** | API, [three public lists](https://openlibrary.org/dev/docs/api/mybooks) | From there only, without progress | |
| **EPUB files** | The files themselves, several at once | | Raetha has some. Reads them: details and cover, not the text |
| **Kindle** | The list that [a script](https://responsive-muse.com/amazon-tools/export-kindle-library/) by others makes | No API found | Raetha uses it. Reads that file, and those of browser extensions as any spreadsheet. See [below](#comixology-and-kindle) |
| Literal, BookWyrm, Libib, CLZ Books, Calibre, Audiobookshelf, Kavita | | | Not checked |

## DVDs and Blu-rays

| Service | Bring in | Stay in step | Status |
| --- | --- | --- | --- |
| **DVD Profiler** | XML | No, a Windows program without an API | Raetha uses it. Reads its file, going by examples: Invelos [never described it](http://www.invelos.com/Forums.aspx?task=viewtopic&topicID=1109232&messageID=3500280). How it marks what is in a box set is a guess that no real file has confirmed |
| **Letterboxd** | CSV | Not clear who gets API access | A diary of films seen, not of discs owned |
| **CLZ Movies** | CSV or text, with columns people choose | No | Read as any spreadsheet |
| **Trakt** | Not wanted, see [below](#trakt-and-simkl) | Owned films there, watched ones back | Raetha uses it. Plugin written. Linking failed with a real account and is fixed since, not yet tried again. [Signs in with a code](https://developer.trakt.tv/docs/authentication-oauth): HoardStuff is registered there |
| **Simkl** | Not wanted, see [below](#trakt-and-simkl) | Watched ones back | Raetha uses it. Plugin written. Linking failed with a real account and is fixed since, not yet tried again. Signs in with a code: HoardStuff is registered there. [Free](https://api.simkl.org/api-rules) for non-commercial use |
| My Movies, Blu-ray.com, Plex, Jellyfin | | | Not checked |

## Music

| Service | Bring in | Stay in step | Status |
| --- | --- | --- | --- |
| **Discogs** | CSV or API | Both ways, by folder, see [below](#discogs). OAuth 1.0a, or a token | Reads its file. Used for details. Plugin for collections written, not yet tried with a real account |
| MusicBrainz collections, CLZ Music, Last.fm, Rate Your Music | | | Not checked |

## Comics

| Service | Bring in | Stay in step | Status |
| --- | --- | --- | --- |
| **Metron** | API | Both ways, see [below](#metron) | Used for details, with a token. Plugin for collections written, not yet tried with a real account. No OAuth |
| **Grand Comics Database** | | Not yet: its [source](https://github.com/GrandComicsDatabase/gcd-django) has a place for collections in the API, still empty | Used for details, without a key: [its API](https://github.com/GrandComicsDatabase/gcd-django/wiki/API) allows 30 requests an hour. Facts are CC BY-SA 4.0. Its covers aren't, and their addresses expire, so they are left out |
| **Marvel Comics, Marvel Unlimited** | No | No | See [below](#marvel) |
| **DC Universe Infinite** | No | No | See [below](#dc) |
| **ComiXology**, now in Kindle | The list that [a script](https://responsive-muse.com/amazon-tools/export-kindle-library/) by others makes in Kindle's web reader | No API found | Raetha asked for it. Reads that file, going by the page's description, not yet tried with a real one. See [below](#comixology-and-kindle) |
| **CLZ Comics** | CSV or text, with columns people choose | No | Reads its file, going by [a description of its columns](https://versedb.com/support/import-export/import-from-clz-comics) |
| **CBZ files** | The files themselves, several at once | | Reads the `ComicInfo.xml` in them, and the first page as the cover. CBR files are RAR archives, which needs a program the image doesn't have |
| **League of Comic Geeks** | A spreadsheet | No API found | Read as any spreadsheet. Its columns aren't checked |
| **Comic Vine** | | | Another source of details, not used: [its API](https://comicvine.gamespot.com/api/) is for non-commercial use only |
| GlobalComix, Komga, Kavita, Key Collector | | | Not checked |

## Board games

| Service | Bring in | Stay in step | Status |
| --- | --- | --- | --- |
| **BoardGameGeek** | CSV, or API | From there only | Raetha uses it. Reads its file, tried with a real one. No OAuth found. The API needs a registered application's token, is for [non-commercial use](https://rpggeek.com/wiki/page/XML_API_Terms_of_Use), and asks for its "Powered by BGG" logo, which is in the footer |
| BG Stats | | | Not checked |

**Expansions.** Three sources say what was made for a game (looked up December 2026):

- **BoardGameGeek** has the most. A game's page in its API links all its expansions, and an expansion links its games with `inbound="true"`. It doesn't say which are small promos, so those go by their name. Up to 20 things can be asked about at once. **Not tried with the real service**, since that needs the token.
- **IGDB** gives each add-on and expansion a `parent_game`. Not tried with a real key either.
- **Wikidata** has "expansion of" (P8646), without a key. Volunteers fill it in, so well-known games have some and most have none. It may call one by another name, such as "Seafarers of Catan", which then shows as missing beside "Catan: Seafarers". `scripts/check_sources.py` asks it.

## Video games

| Service | Bring in | Stay in step | Status |
| --- | --- | --- | --- |
| **IGDB** | | | Used for details, not for lists. [Free](https://api-docs.igdb.com/) for non-commercial use, 4 requests a second, with an application registered at Twitch |
| RAWG, MobyGames | | | Other sources of details, not used. Both want a key and are free for non-commercial use. [RAWG](https://rawg.io/apidocs) asks for a link on every page that shows its data. [MobyGames](https://mobygames.com/info/api) has product codes, but no search by them |
| Steam, PriceCharting, GameEye, Backloggd, CLZ Games | | | Not checked |

## What things are worth

What each service allows, read in its own terms on 2026-12-23. Scryfall, TCGdex and YGOPRODeck have been asked for real, those that need a key not yet.

| For | Service | Used | What it allows |
| --- | --- | --- | --- |
| **Video games** | PriceCharting | With a person's own key | [Paid](https://www.pricecharting.com/api-documentation). Internal use only, and data has to go when the subscription ends. Showing prices to others needs a commercial licence. It has more than games, but its documentation doesn't say what its prices mean for LEGO or coins |
| **LEGO** | BrickEconomy | With a person's own key | [Premium accounts](https://www.brickeconomy.com/api-reference), 100 requests a day, each about one set. Its [terms](https://brickeconomy.com/legal-terms-of-service) give a personal licence. Brickset only has the price when new |
| **Coins** | Numista | With a person's own key | [Free](https://en.numista.com/api/pricing.php) for 2,000 requests a month, so about 1,000 coins when each is asked about every 30 days. No request for several coins at once was found. The check of the sources asks about one coin with it, and never prints the price, since that log is public. Its [licence](https://en.numista.com/api/license.php) forbids keeping what it says, except in one person's private, non-commercial project that isn't shared |
| **Magic cards** | Scryfall | Yes | [Free](https://scryfall.com/docs/api), prices change once a day, 75 cards in a request and [two of those a second](https://scryfall.com/docs/api/rate-limits). Data can't be put behind a payment, but may need a free account |
| **Pokémon cards** | TCGdex | Yes | [Free, without a key](https://tcgdex.dev/markets-prices). Prices are from Cardmarket and TCGplayer. Whether a paid site may show them isn't clear |
| **Yu-Gi-Oh! cards** | YGOPRODeck | Yes | [Free, without a key](https://ygoprodeck.com/api-guide/). One price for each set and rarity. Nothing said about commercial use |
| **Music** | Discogs | No | [Its terms](https://support.discogs.com/hc/en-us/articles/360009334593) don't allow showing prices older than six hours, or using them commercially |
| **Stamps** | Colnect, StampWorld | No | No open source of prices found. Colnect wants an approved application |
| **Exchange rates** | European Central Bank | Yes | [Published daily](https://www.ecb.europa.eu/stats/policy_and_exchange_rates/euro_reference_exchange_rates/html/index.en.html) |

## Pictures of spines

For the shelf. Checked on 2026-12-24. Everyone can also use a photo of their own.

| For | Service | Used | What it has and allows |
| --- | --- | --- | --- |
| **Music** | Cover Art Archive | Yes | [A type for spines](https://wiki.musicbrainz.org/Cover_Art/Types), often the edges of a scan of the back of a CD. Same terms as the covers, which stay their owners' |
| **Music** | Discogs | No | Pictures aren't marked as spines. Its [terms](https://support.discogs.com/hc/en-us/articles/360009334593) count them as restricted, not for commercial use |
| **Books** | Open Library | No | [Covers](https://openlibrary.org/dev/docs/api/covers) and photos of authors only. We found no other service with spines |
| **Films** | TMDB | No | No type for spines found |
| **Board games** | BoardGameGeek | No | Others who build shelves from it [found no sides of boxes](https://layerup.games/game-shelf/whats-new) and draw them |
| **Video games** | LaunchBox Games Database | No | [Has spines](https://forums.launchbox-app.com/topic/70934-box-spine-image-type-is-now-available-on-the-launchbox-games-database/), but we found no terms that let other apps use them. Worth asking |
| **Video games** | MobyGames | No | [Its API](https://mobygames.com/info/api) is for non-commercial use, and [reported to be paid](https://docs.romm.app/5.1.0/getting-started/metadata-providers/). It names front, back and media, no spines |
| **Video games** | GameTDB | No | Whole wrappers for Nintendo and PlayStation games. [Not for websites](https://gametdb.com/Main/FAQ) without permission |
| **Video games** | ScreenScraper | No | Community scans, described as Creative Commons. Its terms for apps, and whether it has spines, aren't checked |

## LEGO sets

| Service | Used for | What it allows |
| --- | --- | --- |
| **Rebrickable** | Details, without a key | [Any purpose, also commercial](https://rebrickable.com/terms/), with a mention. Its [lists](https://rebrickable.com/downloads/) are made daily. Its API can also change someone's sets, with a key |
| **Brickset** | Details, with a key | 100 lookups a day, more [on request](https://www.brickset.com/article/52666/brickset-web-services), and no copies of its site. Its API can also change someone's sets |
| **LEGO's own account** | Nothing | People add sets on [LEGO's site and in its apps](https://www.lego.com/en-us/service/help-topics/article/registering-your-lego-sets). We found no API, export or sharing of that list, and nobody else who reads it. [Its terms](https://lego.com/legal/terms-of-use) don't mention other programs signing in for someone, and reserve its rights on text and data mining. We don't sign in there as someone. Looked for on 25 December 2026 |
| BrickLink | | Not checked |

### Sets that someone has

| Service | Bring in | Stay in step | Status |
| --- | --- | --- | --- |
| **Rebrickable** | API | Both ways, by set list | Plugin written, not yet tried with a real account. [Its API](https://rebrickable.com/api/v3/docs/) wants a key, and a token that it only gives for someone's username and password. Its [terms](https://rebrickable.com/terms/) allow any use and don't say that everyone needs a key of their own, so the server's can serve everyone. One request a second |
| **Brickset** | API, or its CSV as any spreadsheet | Both ways, with whole stars | Plugin written, not yet tried with a real account. [Its API](https://brickset.com/article/52664/api-version-3-documentation) wants a key, and a hash that it only gives for a username and password. Keys are for [apps and websites with users](https://www.brickset.com/article/52666/brickset-web-services), which can ask for more than 100 a day, so the server's can serve everyone. Reading sets counts for the 100 a day, changing them doesn't |

- The field names of Rebrickable's answers come from its documentation and what others wrote about it. Its site can't be reached from where this was built.
- Changing something at Brickset takes its own number for a set, which costs a question. We don't keep those numbers, since that would be a list of everything someone has there.
- Details come from Rebrickable's lists for both, since those know the same numbers and have no limit.

## Card games

| Service | Used for | What it allows |
| --- | --- | --- |
| **Scryfall** | Magic | [Free](https://scryfall.com/docs/api), but nobody may have to pay to see its data. Two searches a second. Has daily prices |
| **TCGdex** | Pokémon | [Free](https://tcgdex.dev/faq), its database is open source. Nothing said about commercial use. Has prices |
| **YGOPRODeck** | Yu-Gi-Oh! | [Free](https://ygoprodeck.com/api-guide/), 20 requests a second. Pictures have to be kept here. Nothing said about commercial use. Has prices |
| Moxfield, Archidekt, ManaBox | | Collections of cards. Not checked |

HoardStuff recognizes a card by a list of fingerprints, which `scripts/card_pictures.py` makes from the small pictures of every source that lists them, now all three. It asks for each picture once and keeps 32 bytes that no picture can be made from, with what tells one card from another: its number there, name, set, number in the set and year. No rules, stories or pictures are passed on: a server asks the source itself for the few cards that look alike. Scryfall sets no limit for its pictures, TCGdex asks to be considerate, and YGOPRODeck wants each picture asked for only once. To know the card and its printing, the phone loads small pictures of up to twenty cards that it could be, and then those of its printings, the same ones the results show. It keeps them while the page is open, so a deck with many of one card asks once. Both Scryfall and TCGdex let other pages read them. `static/early-sets.bin` was learned from Scryfall's scans of sets up to 1999, and is only weights: no card can be made from it.

The small print is read by [tesseract-wasm](https://github.com/robertknight/tesseract-wasm) (BSD 2-Clause), which is the [Tesseract](https://github.com/tesseract-ocr/tesseract) text reader for browsers, with its English data (both Apache 2.0). They are in `static/vendor/tesseract-wasm`, so no other site is asked for them.

### Card games to add

Looked up on 26 December 2026, on the services' own pages where linked. Nothing was asked of them for real, so check the terms and the pictures again before building one. The order is that of [TCGplayer's sales](https://seller.tcgplayer.com/blog/best-selling-trading-card-games-q3-2026) from July to September 2026. The last three aren't in its first ten. How numbers look on the cards is from memory.

| Game | Card database | Scanning |
| --- | --- | --- |
| **One Piece** | [OPTCG API](https://optcgapi.com/documentation): free, no key, asks for few requests a day. Prices come from TCGplayer. Pictures of promos are incomplete | Needs joined codes, `OP01-001` |
| **Riftbound** | [Riftcodex](https://riftcodex.com/faq): no key, unofficial. Riot has [an API of its own](https://developer.riotgames.com/policies/riftbound), but every app has to be registered, only its pictures may be used, and apps for a small, personal audience aren't approved. Ask Riot first | `001/298` can be read already |
| **Disney Lorcana** | [Lorcast](https://lorcast.com/docs/api): free, no key, 10 requests a second, pictures and daily prices. Nobody may have to pay to see its data, as with Scryfall | `1/204` can be read already. The set is a single digit, which can't |
| **Gundam**, **Union Arena**, **Dragon Ball Super: Fusion World** | No open one found, only general services with several games | Needs joined codes |
| **Star Wars: Unlimited** | [SW-Unlimited-DB](https://sw-unlimited-db.com/cards) has an address for programs and shows prices. No documentation or terms found | A number and the letters of the set, as on Magic cards |
| **Flesh and Blood** | [the-fab-cube](https://github.com/the-fab-cube/flesh-and-blood-cards): all cards and printings as files that anyone may use. No prices mentioned, and it isn't clear where pictures would come from | Needs joined codes, `WTR001` |
| **Digimon** | [Digimon TCG API](https://www.freepublicapis.com/digimon-tcg-api): free, no key, 15 requests in 10 seconds, meant for fan sites | Needs joined codes, `BT1-010` |

[TCGCSV](https://tcgcsv.com/docs) has the numbers, pictures and prices of all games at TCGplayer as files, so one plugin could serve every game. But [TCGplayer's terms](https://help.tcgplayer.com/hc/en-us/articles/360061115874) don't let anyone get its prices through someone else, so ask TCGplayer before using it. That may also touch the prices of the OPTCG API.

## Sports cards, coins and stamps

None of these fits an app that keeps details and shows them to others.

| Service | What it allows |
| --- | --- |
| **Numista** (coins) | [Its licence](https://en.numista.com/api/license.php) forbids storing its details, except in one person's private project that isn't shared. We only take prices, for whoever has a key |
| **CardSight AI** (sports cards) | [Only a short cache](https://cardsight.ai/terms), and terms with every user. 750 requests a month are free |
| **SportsCardsPro** (sports cards) | [A paid subscription](https://sportscardspro.com/api-documentation), and a commercial licence for use in an app |
| **Colnect** (coins, stamps) | Approves each application. Its terms aren't checked |
| Trading Card Database, Beckett, CollX, StampWorld | Not checked |

### Coin and stamp lists

What a book of coins or stamps needs is a list of all there are. Looked at on 24 December 2026:

| Source | What it allows |
| --- | --- |
| **US Mint** | [Its terms](https://www.usmint.gov/policies/terms-of-use) put what the government makes outside US copyright, but not everything on its site is the government's, any other reuse wants permission, and designs may belong to someone. Its [production figures](https://catalog.data.gov/) have no file to download and no licence stated. Good for checking facts |
| **Numista**, **Colnect** | As above |
| Stamp catalogues (Scott, Michel, Stanley Gibbons) | The numbers belong to their publishers. We ship none. People can type the ones they use |
| **StampData** | States no licence for using its data elsewhere |
| **Smithsonian National Postal Museum** | "Usage conditions apply" on the record looked at, which had no catalogue number |
| **Nomisma.org** (ancient coins) | Lists types of ancient coins. Its licence isn't checked |

So the coin books are ours: only years, mints and names of designs, which are facts, checked against several published tables. No text, numbers or pictures of a catalogue.

## Anything else

Any CSV or tab-separated file with a title column can be read. Columns are recognised by their usual names, and can be chosen by hand.

## Goodreads

Two-way sync isn't possible, and neither is reading progress.

- **API:** Goodreads gives out no new keys and plans to retire the API ([its help page](https://help.goodreads.com/s/article/Does-Goodreads-support-the-use-of-APIs), read through [a copy](https://anilkeshwani.github.io/garden/Clippings/Does-Goodreads-support-the-use-of-APIs)).
- **RSS:** the feeds that let other tools follow a shelf [ended in October 2026](https://www.goodreads.com/blog/show/20-more-rss-feeds).
- **Reading its pages by program:** its [terms](https://goodreads.com/terms) rule out robots and data gathering tools. It would also mean keeping a person's Amazon sign-in here. We don't do it.
- **File out:** [its export page](https://www.goodreads.com/review/import), on a computer. A real file was tried in December 2026. It has a column for copies owned, which few people fill in, so what someone read says nothing about what they have. It doesn't mark comics, writes years before Christ as negative, and gives many Kindle editions no ISBN. It [has](https://booksofbrilliance.com/2026/12/17/export-goodreads-library-csv/) shelves, ratings, reviews, private notes, the last date read and the number of reads. It has no progress and no earlier read dates.
- **The copy of someone's personal data**, which Goodreads sends on request, is a zip of about 40 zips with JSON in them (seen December 2026). `shelvings` has each book's shelf, `reading_sessions` when it was started and finished, `reviews` the ratings and reviews. Books are named only by title and series, without author, ISBN or number, and nothing says how far someone is. A title alone finds the wrong book too easily, so HoardStuff says which file to get instead. The rest is about the person, such as addresses and visits.
- **File in:** the same page takes a CSV, so HoardStuff can write one. Not confirmed: whether that changes books already on someone's shelves, or only adds new ones.

## Hardcover

- [Its API](https://docs.hardcover.app/api/getting-started) is documented, and free for 60 requests a minute and 5,000 a day. It is in beta.
- Each person makes a key, and picks what it may do and when it ends. Hardcover may also reset keys without notice. For apps that many people sign in to it asks for [OAuth](https://docs.hardcover.app/api/oauth/), so that is what HoardStuff uses.
- Progress is in pages, or in seconds for audiobooks.
- **Series:** `series` and `book_series` list the books of one with their places. Several books can have the same place, such as translations, so HoardStuff takes the one that most people have. It only answers someone who linked their account. Not tried with a real account: written from [its pages](https://docs.hardcover.app/api/graphql/schemas/books).

## Trakt and Simkl

Both keep what someone has watched anywhere: at the cinema, with friends, or streamed. Bringing that in would make a collection look far bigger than it is.

- **Trakt's client ID is a developer one,** which at most 16 people can sign in with. Before a release for everyone, ask Trakt for a production one, which is separate. It wants a privacy policy on the website, and to be named there.
- **Signing in differs.** Trakt wants JSON, calls the device code `code`, and answers a bare 400 both while someone hasn't said yes and when the request is wrong. So a mistake there looks like waiting. Simkl follows the standard, and gives an account's name only to a GET. Raetha tried both on 23 December 2026: neither got past that, and both are fixed since.
- **To Trakt:** what is owned goes into its collection list, which is meant for that.
- **Limits at Trakt:** [announced for 2026](https://forums.trakt.tv/t/updating-trakt-limits-for-2026/101592): 100 things in the physical library of a free account and 10,000 with VIP, 1,000 and 100,000 in the digital one. In October 2026 they were [said not to be applied yet](https://github.com/Taxel/PlexTraktSync/discussions/2407). Its forum has closed since. [A full account answers 420](https://developer.trakt.tv/docs/user-account-limits); HoardStuff then says how many things didn't fit, and counts disc and digital apart.
- **Things on disc at Trakt** will [need a format and a resolution](https://forums.trakt.tv/t/update-on-physical-library-handling/99933), also from other apps, or not count as physical. Trakt said in February 2026 that its new website asks for them. The plugin sends both: 1080p for Blu-ray, 2160p for 4K, and for a DVD 480 or 576 lines, going by the country its barcode starts with, or by region 1. Without either it sends no resolution. Not checked: how Trakt spells them, since its list couldn't be read, and anything with a real account.
- **To Simkl:** nothing. [Its lists](https://api.simkl.org/api-reference/simkl/add-to-list) are watching, plan to watch, on hold, dropped and completed. None means owned, and using one would change someone's watch history.
- **From both:** whether and when an owned film was watched, matched by its TMDB number, or its title and year without one. Anything not owned is ignored.
- **Pages:** since [July 2026](https://github.com/trakt/trakt-api/discussions/775) Trakt gives long lists in pages, and only the first 100 when nobody asks for more. The plugin asks for all of them.
- **Series** are one thing there, and here as many as there are sets of seasons. A set is watched when all its seasons are. The lists don't say how many episodes a season has, so for series that someone has here HoardStuff asks for them one at a time: Trakt's `shows/{id}/progress/watched`, and Simkl's `tv/episodes/{id}`. It asks again only when more was watched.
- **Not tried with a real account:** series. Trakt's pages about these addresses couldn't be read while this was made, so the plugin follows how these worked before and what libraries for them say. Sending a season with `collected_at` and `media_type` is the least certain part. When series can't be read, films still sync and the Sync page shows the problem.
- **Changes at Simkl:** [its guide](https://api.simkl.org/guides/sync) doesn't say whether a changed series comes with all its episodes or only the new ones. When there are fewer than its own count, the whole list is fetched again.
- **Not yet:** anime from Simkl. It is a list of its own, where a season can be several titles. `extended=full_seasons_tmdb` gives TMDB's numbers for each episode.
- Each person's own "watched" status and dates are kept beside a film already, as reading status is for books.

## Metron

- [Its data](https://metron-project.github.io/blog/commercial-api-use) is CC BY-SA 4.0, and commercial use is allowed: name Metron, link to it and the licence, and share changed data the same way. The footer does that.
- **Covers aren't part of that licence.** Metron shows them as fair use. At home that is a picture beside a comic you own. A public or paid site has to decide for itself.
- **Whose token:** [Metron asks](https://metron-project.github.io/blog/commercial-api-use) apps that many people use to let each sign in with their own account, and not to ship with one that all users share. It names self-hosted servers among those apps. So everyone enters their own, and the server can't have one. 20 requests a minute and 5,000 a day.
- **To Metron:** the issue, how many copies, print or digital, the days it was read, and whole stars. Its API can't take a read back, or change a number of copies, so HoardStuff doesn't try.
- **From Metron:** the same, and the grade. Store, price and place are left where they are.
- **Runs:** `series/{id}/issue_list` has every issue of a run, 100 to a page. The books that collect it are a series of the same name and year, so its type tells them apart. Not tried with a real token yet.

## Discogs

- [Its terms](https://support.discogs.com/hc/en-us/articles/360009334593), last changed in May 2025, tell two kinds of data apart. **Facts about releases** (titles, artists, labels, formats, tracks, barcodes) are CC0. **Pictures, prices and what is in someone's collection** are restricted: not for any commercial purpose, and not to be passed on.
- So HoardStuff takes facts, and no pictures or prices. A cover comes from the Cover Art Archive when MusicBrainz knows the same release. A paid service would need an agreement before it syncs collections.
- **Six hours:** nothing may be shown that is more than six hours older than what Discogs has. Answers to a search are kept for six hours at most. Facts that someone saved with a thing are theirs from then on, and stay. That is our reading of terms that don't mention it: ask Discogs before a public service relies on it.
- "Data provided by Discogs.", with a link, stands beside what it gave, and the notice it asks for is in the footer.
- **Signing in** is OAuth 1.0a, with a consumer key and secret for each application. The secret can't be in our source, so each server has its own. A person can make a token without one. Neither runs out.
- [60 requests a minute](https://www.discogs.com/developers). Since 1 December 2026 it [answers nothing](https://github.com/jmfontaine/discogs-sdk/issues/302) without a key or token.
- **To Discogs:** the release, once for each copy, in the folder that the collection syncs with, and whole stars. A release is found by its barcode, or else artist and catalogue number, and is left out when several pressings fit.
- **From Discogs:** releases, how many copies, ratings, and for something new also its grades and notes. HoardStuff never removes or moves anything there.

## Marvel

Digital comics bought or redeemed at Marvel can't be brought in or kept in step.

- Marvel Unlimited [stops at the end of December 2026](https://www.online-tech-tips.com/marvel-unlimited-shutting-down-webtoon-replacement/). The Marvel Comics app, which WEBTOON runs, [takes its place](https://comicsdeck.com/marvel-comics-app-webtoon-migration-guide/), and takes over a library once if its owner asks.
- We found no API and no export for either. Reading the app's own traffic would need someone's password, which we don't ask for.
- Marvel's old developer API only had facts about comics, never someone's library, and is reported to be gone.

## ComiXology and Kindle

- ComiXology's own app [closed in December 2023](https://en.wikipedia.org/wiki/ComiXology). What people bought there is in Kindle.
- We found no API that lets another program see someone's Kindle list, so nothing can be kept in step.
- The script says which things are comics, how someone got them (bought, Kindle Unlimited, shared by family) and how far they read.
- **Amazon's own data download** has files on what someone owns (`Digital.Content.Ownership`) and [comes within days](https://blog.hackerific.net/2026/03/26/exploring-amazon-data-exports/) of asking. Amazon doesn't describe their contents, so reading them waits for a real one. It isn't known whether they tell comics from books.

## DC

- **DC Universe Infinite** is DC's own app. It is [a subscription](https://lowkeycomics.com/digital-comics-platforms-compared/): what is in it is for reading, and nobody owns it. So there is no collection to bring in, only what someone read.
- We found no API and no export for that either. [DC's terms](https://dc.com/terms) forbid taking data out of the service by program, and letting anyone else use an account.
- **DC comics to keep** are sold at Amazon. ComiXology's app [went into Kindle](https://en.wikipedia.org/wiki/ComiXology) in December 2023, so those come along in the list from [Kindle](#comixology-and-kindle).

## Icons

An icon shows beside a service when two things are true: its drawing is free to use, and the service doesn't forbid it. The icon still belongs to the service, and only says which one is meant. Others get the first letter of their name. We don't draw look-alikes: an icon that looks like someone's mark is still taken for it, and Trakt, Simkl and Discogs forbid copies outright. Checked on 2026-12-24.

Each icon is `icon.svg` in the folder of its package. Those of services are black on a white tile in every theme, or in their own colours, since several services allow no others. [Simple Icons](https://simpleicons.org) is CC0, and [selfh.st/icons](https://github.com/selfhst/icons) CC BY 4.0. Both only give away the drawing, and not the service's trademark.

| Service | Icon | Drawing from | What the service says |
| --- | --- | --- | --- |
| **TMDB** | Yes | Simple Icons | [Only its approved logos](https://developer.themoviedb.org/docs/faq), in white, black or its own colours, unchanged, and in an app's credits. So it is in the footer too |
| **Trakt** | Yes | Simple Icons | [Allowed](https://developer.trakt.tv/docs/api-use-policy), with [its own versions](https://app.trakt.tv/branding) only, not recoloured. We couldn't download those here, so nobody has compared ours with the newest one |
| **Simkl** | Yes | Simple Icons | [Allowed](https://simkl.com/about/branding/): black on light or white on dark, 16 pixels or more, from its original files. Not compared with those either |
| **MusicBrainz** | Yes | [MetaBrainz](https://github.com/metabrainz/metabrainz-logos) | CC BY-SA 4.0. Not to be recoloured, faded or put on a busy background |
| **BoardGameGeek** | Yes | Simple Icons | Public apps [have to show "Powered by BGG"](https://boardgamegeek.com/using_the_xml_api), unchanged from its own files, large enough to read and linked to its site. It is in the footer, the reversed one on dark pages |
| **IGDB** | Yes | Simple Icons | Nothing found. Twitch's trademark policy couldn't be read |
| **Wikidata** | Yes | Simple Icons | Wikimedia has [a trademark policy](https://meta.wikimedia.org/wiki/Trademarks), of which we could only read parts. Those say not to change a logo |
| **Hardcover** | Yes | selfh.st/icons | Nothing found |
| **Discogs** | Yes | Simple Icons | [Copies are forbidden](https://support.discogs.com/hc/en-us/articles/360009207054-Application-Name-and-Description-Policy). The page with its brand guidelines has no rules for the logo |
| **Google Books** | No | | [Google's logo](https://developers.google.com/books/branding) may not be on a page with those of other search services |
| **Scryfall** | No | | [Its terms](https://scryfall.com/docs/api) say not to use its logo in a way that suggests it endorses you. No free drawing found |
| **Numista** | No | | [Its licence](https://en.numista.com/api/license.php) only allows its name and branding if they don't mislead. No free drawing found |
| **Goodreads** | No | | [Its terms](https://goodreads.com/terms) keep its logos to itself |
| Open Library, StoryGraph, Kindle, CLZ Comics, DVD Profiler, Metron, Grand Comics Database, Rebrickable, Brickset, TCGdex, YGOPRODeck, UPCitemdb, PriceCharting, BrickEconomy | No | | No free drawing found, and no rules for the logo |

The icons of types, features and files (EPUB, comic files) are our own drawings, CC0 like the types. They show what is collected and nobody's logo. Checked on 2026-12-27:

| Maker | What it says |
| --- | --- |
| **LEGO** | [Its logo may never be on an unofficial site](https://www.lego.com/legal/notices-and-policies/fair-play). The name may be used for its sets. So there is a plain brick, without the logo on its studs |
| **Magic: The Gathering** (Wizards of the Coast) | [No logos or trademarks without written permission](https://company.wizards.com/en/legal/fancontentpolicy). So there is a card with a flame, and not one of its symbols |
| **Yu-Gi-Oh!** (Konami) | [No trademarks without written permission](https://www.yugioh-card.com/eu/website-terms/). A card with a star |
| **Pokémon** | No permission found. A card with a paw, and not its ball |

## Consoles and computers

A video game shows what it is played on. The logos of the makers aren't used for that. Checked on 2026-12-24:

| Maker | What it says |
| --- | --- |
| **Apple** | [No logo without a licence](https://www.apple.com/legal/intellectual-property/guidelinesfor3rdparties.html). Names such as Mac may be used to say what something works with |
| **Microsoft** (Xbox, Windows) | [No logos, icons or designs without a licence](https://www.microsoft.com/en-us/legal/intellectualproperty/trademarks). Names may be used in text |
| **Valve** (Steam) | [Only its own artwork](https://partner.steamgames.com/doc/marketing/branding), unchanged and standing by itself, so not on a coloured spine |
| **Sony** (PlayStation) | [Its notice](https://www.playstation.com/en-bg/legal/copyright-and-trademark-notice/) says they are trademarks, and nothing about use by others |
| **Nintendo** | No rules found, and no free drawing in Simple Icons |
| **Linux** | [Tux is free to use](https://kernel.org/doc/Documentation/images/COPYING-logo) with a word of thanks. Not used, so that all marks look alike |

So `inventory/machines.py` has drawings of our own, of kinds of machines: a controller, a handheld, a laptop. They aren't look-alikes of a logo or of one product. The name beside each says which one it is.

## Order to build in

1. BoardGameGeek, from there to here.