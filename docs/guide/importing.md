# Bringing in a list

Did you keep your list somewhere else? Open the collection it should go in, choose **Add**, then **bring in a whole list**. Choose the file, and you see what is in it before anything is added.

## Where to get the file

| From | For | How |
| --- | --- | --- |
| Goodreads | Books | On a computer: My Books, then Import and export, then Export Library |
| StoryGraph | Books | Manage Account, then Export StoryGraph Library |
| EPUB files | Books | Choose the .epub files themselves, up to 100 at once. The details and cover are kept, not the book |
| CLZ Comics | Comics | In CLZ: Export to CSV or text. Take along as many columns as you like, at least Series and Issue |
| Comic files | Comics | Choose the .cbz files themselves, up to 100 at once. They need the details that programs such as ComicTagger write in them. The details and the cover are kept, not the comic |
| DVD Profiler | Films | In the Windows program: File, then Export Profile Data, as XML |
| Discogs | Music | On your Collection page: the settings at the top right, then Export my collection |
| BoardGameGeek | Board games | On your Collection page, signed in: Download board games |
| Another HoardStuff | Any collection | [Export](export.md) as JSON, with or without the pictures |
| Anything else | Any collection | A spreadsheet saved as CSV, with one thing on each line and headings at the top |

HoardStuff recognises the file by what is in it. For a spreadsheet of your own it guesses what the columns are: open **What the columns mean** to correct it.

## What gets added

- **Lists:** tick the shelves or folders you want. Lists of things you only want to have start unticked. You can put those on a [wish list](wishes.md) instead.
- **A friend's copy isn't yours.** In a shared collection, a thing your list says you own is added even when someone else has it there. A book you only read is matched with theirs.
- **Goodreads doesn't know what you own.** Its shelves say what you have read. If you filled in how many copies you own, you can add only those.
- **What you have already** isn't added twice. It is recognised by its number at that service, its barcode or ISBN, or its title and maker. Anything that was empty is filled in, and nothing you have is replaced. You can bring in a newer file later the same way.
- **What you paid** is kept as a number, without its currency.
- **Where it is** becomes a [place](places.md). Write `Study > Shelf 2` for one place inside another. A text that is too long for a name stands whole in the note of its place.
- **Tags and extra shelves** become [lists](lists.md) of your own, unless you untick that. A tag with the name of a list you have goes in that one, so others see it there if you shared that list.

## Covers and missing details

Leave **Look up covers and missing details afterwards** ticked, and HoardStuff asks its [sources](lookups.md) about each new thing. It takes a few seconds for each, so a long list can take hours. That goes on by itself while the server runs. What the file says stays as it is.

A book or album without an ISBN or barcode only gets a cover and what is true of every edition, because its title alone doesn't say which one you have.

## You and this book

What you read, when, your rating and your review come along, and only you see them. They stand on the thing's own page under **You and this book**, where you can also fill them in yourself: how far you are, when you started and finished, and what you think of it. Films, board games and video games have the same. Everyone who can see a thing can keep their own.

A newer file replaces your rating, review and dates with what it says.
