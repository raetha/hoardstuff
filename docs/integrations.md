# Other services

Services HoardStuff could bring lists in from or stay in step with, by what they are for. It doubles as the backlog for them, so add a line for any that are missing. Each becomes a [plugin](plugins.md). Checked on 2026-12-23.

- **Bring in** is a file or an API. **Stay in step** needs an API that the service lets others use, and belongs to one person, not to the server.
- *Raetha uses it* puts a service first. *Reads its file* means that the plugin is written and waits for the import screen. *Not checked* means that nobody has looked at what it allows.

## Books

| Service | Bring in | Stay in step | Status |
| --- | --- | --- | --- |
| **Goodreads** | CSV | No, see [below](#goodreads) | Raetha uses it. Reads its file |
| **Hardcover** | API | Both ways, with progress | Raetha chose it for syncing. Plugin written, not yet tried with a real account |
| **StoryGraph** | CSV | No. An API is [marked long-term](https://roadmap.thestorygraph.com/features/posts/an-api) | Reads its file |
| **LibraryThing** | Tab-separated file | No. Its [API](https://www.librarything.it/developer/documentation/bookjson) is for showing books in a browser | Read as any spreadsheet |
| **Open Library** | API, [three public lists](https://openlibrary.org/dev/docs/api/mybooks) | From there only, without progress | |
| Literal, BookWyrm, Libib, CLZ Books, Calibre, Audiobookshelf, Kavita | | | Not checked |

## DVDs and Blu-rays

| Service | Bring in | Stay in step | Status |
| --- | --- | --- | --- |
| **DVD Profiler** | XML | No, a Windows program without an API | Raetha uses it. Reads its file, going by examples: Invelos [never described it](http://www.invelos.com/Forums.aspx?task=viewtopic&topicID=1109232&messageID=3500280) |
| **Letterboxd** | CSV | Not clear who gets API access | A diary of films seen, not of discs owned |
| **CLZ Movies** | CSV or text, with columns people choose | No | Read as any spreadsheet |
| Trakt, My Movies, Blu-ray.com, Simkl, Plex, Jellyfin | | | Not checked |

## Music

| Service | Bring in | Stay in step | Status |
| --- | --- | --- | --- |
| **Discogs** | CSV | Both ways: [its API](https://www.discogs.com/developers) lists, adds, changes and removes, 60 requests a minute | Reads its file |
| MusicBrainz collections, CLZ Music, Last.fm, Rate Your Music | | | Not checked |

## Board games

| Service | Bring in | Stay in step | Status |
| --- | --- | --- | --- |
| **BoardGameGeek** | CSV, or API | From there only | Raetha uses it. Reads its file. The API needs a registered application's token, is for [non-commercial use](https://rpggeek.com/wiki/page/XML_API_Terms_of_Use), and asks for a "Powered by BGG" logo |
| BG Stats | | | Not checked |

## Types we don't have yet

| Type | Services | What we know |
| --- | --- | --- |
| **Lego kits** | Brickset, Rebrickable, BrickLink | [Brickset](https://brickset.com/article/52664/api-version-3-documentation) and [Rebrickable](https://rebrickable.com/api/v3/docs/) both let an account's sets be read and changed, with a key |
| **Coins and banknotes** | Numista | Its API has let people [read and change their collection](https://pl.numista.com/forum/topic118560.html) since 2022 |
| **Stamps** | Colnect, StampWorld | Not checked |
| **Magic: The Gathering** | Scryfall for details; Moxfield, Archidekt, ManaBox for collections | [Scryfall](https://scryfall.com/docs/api) documents an API. The others not checked |
| **Pokémon and other card games** | Pokémon TCG API, TCGplayer | Not checked |
| **Baseball and other sports cards** | Trading Card Database, SportsCardsPro, CollX, Beckett | [SportsCardsPro](https://sportscardspro.com/api-documentation) documents an API and CSV downloads. The others not checked |
| **Video games** | IGDB, RAWG, Steam, PriceCharting, GameEye, Backloggd | Not checked |
| **Comics** | Comic Vine, League of Comic Geeks, CLZ Comics | Not checked |

## Anything else

Any CSV or tab-separated file with a title column can be read. Columns are recognised by their usual names, and can be chosen by hand.

## Goodreads

Two-way sync isn't possible, and neither is reading progress.

- **API:** Goodreads gives out no new keys and plans to retire the API ([its help page](https://help.goodreads.com/s/article/Does-Goodreads-support-the-use-of-APIs), read through [a copy](https://anilkeshwani.github.io/garden/Clippings/Does-Goodreads-support-the-use-of-APIs)).
- **RSS:** the feeds that let other tools follow a shelf [ended in October 2026](https://www.goodreads.com/blog/show/20-more-rss-feeds).
- **Reading its pages by program:** its [terms](https://goodreads.com/terms) rule out robots and data gathering tools. It would also mean keeping a person's Amazon sign-in here. We don't do it.
- **File out:** My Books, Import and export, on a computer. It [has](https://booksofbrilliance.com/2026/12/17/export-goodreads-library-csv/) shelves, ratings, reviews, private notes, the last date read and the number of reads. It has no progress and no earlier read dates.
- **File in:** the same page takes a CSV, so HoardStuff can write one. Not confirmed: whether that changes books already on someone's shelves, or only adds new ones.

## Hardcover

- [Its API](https://docs.hardcover.app/api/getting-started) is documented, and free for 60 requests a minute and 5,000 a day. It is in beta.
- Each person makes a key, and picks what it may do and when it ends. Hardcover may also reset keys without notice. For apps that many people sign in to it asks for [OAuth](https://docs.hardcover.app/api/oauth/), which a public hoardstuff.com would need.
- Progress is in pages, or in seconds for audiobooks.

## Order to build in

1. The import screen, for every file that can be read.
2. Linking a Hardcover account, both ways with progress.
3. BoardGameGeek, from there to here.
4. A file for Goodreads to take in, along with export.
5. Discogs, both ways.
