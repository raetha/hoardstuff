# Other trackers

Which services HoardStuff could bring lists in from or stay in step with, and what each one allows. Checked on 2026-12-23. "Not confirmed" marks what the official pages didn't show or couldn't be opened.

- **Import** is a file a person takes out of the other service and uploads here. It can be repeated: the tracker's own number for each thing says what is already here.
- **Sync** needs an API that the service lets others use, and belongs to one person, not to the server.

## Goodreads

Two-way sync isn't possible, and neither is reading progress.

- **API:** Goodreads gives out no new keys and plans to retire the API ([its help page](https://help.goodreads.com/s/article/Does-Goodreads-support-the-use-of-APIs), read through [a copy](https://anilkeshwani.github.io/garden/Clippings/Does-Goodreads-support-the-use-of-APIs)).
- **RSS:** the feeds that let other tools follow a shelf [ended in October 2026](https://www.goodreads.com/blog/show/20-more-rss-feeds).
- **Reading its pages by program:** its [terms](https://goodreads.com/terms) rule out robots and data gathering tools. It would also mean keeping a person's Amazon sign-in here. We don't do it.
- **File out:** My Books, Import and export, on a computer. It [has](https://booksofbrilliance.com/2026/12/17/export-goodreads-library-csv/) shelves, ratings, reviews, private notes, the last date read and the number of reads. It has no progress and no earlier read dates.
- **File in:** the same page takes a CSV, so HoardStuff can write one. Not confirmed: whether that changes books already on someone's shelves, or only adds new ones.

So: import its file as often as you like, and later write a file that Goodreads can take in.

## Books

| Service | Bring in | Stay in step | Notes |
| --- | --- | --- | --- |
| **Goodreads** | CSV, **read now** | No | See above |
| **Hardcover** | API | **Both ways, with progress** | The best replacement. [Documented API](https://docs.hardcover.app/api/getting-started), free for 60 requests a minute and 5,000 a day. Each person makes a token, which expires. It is in beta, and may reset tokens. Apps for several people should use [its OAuth](https://docs.hardcover.app/api/oauth/) |
| **StoryGraph** | CSV, **read now** | No | An API is [marked long-term](https://roadmap.thestorygraph.com/features/posts/an-api) |
| **LibraryThing** | Tab-separated file, as any spreadsheet | No | Its [JSON API](https://www.librarything.it/developer/documentation/bookjson) is for showing books in a browser |
| **Open Library** | API, public reading logs | Reading only | [Three lists](https://openlibrary.org/dev/docs/api/mybooks): want to read, reading, read. No progress |

## DVDs and Blu-rays

| Service | Bring in | Stay in step | Notes |
| --- | --- | --- | --- |
| **DVD Profiler** | XML, **read now** | No | A Windows program without an API. Invelos [never published](http://www.invelos.com/Forums.aspx?task=viewtopic&topicID=1109232&messageID=3500280) a description of the file, so the reader follows examples |
| **CLZ Movies** | CSV or text, as any spreadsheet | No | People choose its columns |
| **Letterboxd** | CSV | Not confirmed | A diary of films seen, not of discs owned, so it fits only if we track watching. Who gets API access isn't confirmed |
| **Trakt** | API | Possible | Not looked into. Has a collection list, mostly filled by media servers |

## Music

| Service | Bring in | Stay in step | Notes |
| --- | --- | --- | --- |
| **Discogs** | CSV, **read now** | **Both ways** | [Its API](https://www.discogs.com/developers) lists, adds, changes and removes what is in a collection, custom fields included. 60 requests a minute with a person's token |

## Board games

| Service | Bring in | Stay in step | Notes |
| --- | --- | --- | --- |
| **BoardGameGeek** | CSV, **read now** | From BoardGameGeek only | Its XML API needs a [registered application's token](https://rpggeek.com/wiki/page/XML_API_Terms_of_Use), is for non-commercial use, asks for a "Powered by BGG" logo, and only reads |

## Anything else

Any CSV or tab-separated file with a title column can be read. Columns are recognised by their usual names, and can be chosen by hand.

## Order to build in

1. The import screen, for every file marked **read now**.
2. Hardcover, both ways with progress, if someone here uses it.
3. A file for Goodreads to take in, along with export.
4. Discogs, both ways.
5. BoardGameGeek, from there to here.
