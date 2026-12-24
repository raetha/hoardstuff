# Bringing in a list

Did you keep your list somewhere else? Open the collection it should go in, choose **Add**, then **bring in a whole list**. Choose the file, and you see what is in it before anything is added.

## Where to get the file

| From | For | How |
| --- | --- | --- |
| Goodreads | Books, comics | On a computer: [this page at Goodreads](https://www.goodreads.com/review/import), then Export Library. See [below](#goodreads) |
| StoryGraph | Books | Manage Account, then Export StoryGraph Library |
| EPUB files | Books | Choose the .epub files themselves, up to 100 at once. The details and cover are kept, not the book |
| CLZ Comics | Comics | In CLZ: Export to CSV or text. Take along as many columns as you like, at least Series and Issue |
| Kindle and ComiXology | Comics, books | Amazon has no export, but a script makes a list in your browser, see [below](#kindle-and-comixology) |
| Comic files | Comics | Choose the .cbz files themselves, up to 100 at once. They need the details that programs such as ComicTagger write in them. The details and the cover are kept, not the comic |
| DVD Profiler | Films | In the Windows program: File, then Export Profile Data, as XML |
| Discogs | Music | On your Collection page: the settings at the top right, then Export my collection |
| BoardGameGeek | Board games | On your Collection page, signed in: Download board games |
| Another HoardStuff | Any collection | Better on its [own page](export.md#bring-an-export-back), for all your collections at once. Choosing the file here leads there too |
| Anything else | Any collection | A spreadsheet saved as CSV, with one thing on each line and headings at the top |

HoardStuff recognises the file by what is in it. For a spreadsheet of your own it guesses what the columns are: open **What the columns mean** to correct it.

## Goodreads

1. On a computer, sign in to Goodreads and open [goodreads.com/review/import](https://www.goodreads.com/review/import). It isn't in the app. To find it yourself: My Books, then **Import and export** under Tools, on the left.
2. Choose **Export Library** at the top, and wait until a link to your file appears below it. A long list can take some minutes.
3. Choose the link, which saves a CSV file, and bring that in here.

Goodreads knows what you read, and rarely what you own. So nothing starts ticked unless you filled in there how many copies you own: tick what you have, whether on paper or as an ebook. The format, publisher and ISBN are those of the edition on your shelf at Goodreads. If yours are another format, [change several things at once](collections.md#change-several-at-once) afterwards.

It doesn't mark comics either. HoardStuff takes a title such as "Batman #1" for one. Bring the same file in at a collection of comics, and tick the comics there.

Goodreads can also send you a copy of all your personal data, as a zip file. That one names your books without their authors or ISBNs, so HoardStuff can't use it.

## Kindle and ComiXology

ComiXology's app went into Kindle in 2023, and the comics bought there are now among your Kindle books. Amazon gives no other program access to them, so the list takes a few steps, on a computer:

1. Open [this page by Responsive Muse](https://responsive-muse.com/amazon-tools/export-kindle-library/) and follow it to add its bookmark to your browser. It is made by others, runs where you are signed in to Amazon, and can break when Amazon changes something.
2. Sign in to Kindle's web reader, choose the bookmark, and save the list as CSV.
3. Bring that file in, once in a collection of comics and once in one of books, if you want both.

HoardStuff ticks only what you bought and what fits the collection. What you borrowed, such as with Kindle Unlimited, is there to tick too. The list says how far you read, and HoardStuff takes the series and number out of names such as "Batman (2016-) #50". It has no dates or prices.

Lists that other browser extensions make can be read as a spreadsheet.

## What gets added

- **What you tick:** you see everything in the file. What it says you own starts ticked. What it only says you read, watched or want doesn't, because you may have borrowed it. Tick a whole shelf or folder at once, everything, or a row of things by holding Shift. A file of more than 3,000 things can only be ticked by list.
- **What you only want** can go on a [wish list](wishes.md) instead.
- **A friend's copy isn't yours.** In a shared collection, a thing your list says you own is added even when someone else has it there. A book you only read is matched with theirs.
- **What you have already** isn't added twice. It is recognised by its number at that service, its barcode or ISBN, or its title and maker. Anything that was empty is filled in, and nothing you have is replaced. You can bring in a newer file later the same way.
- **Box sets** in a file from DVD Profiler come in as boxes, with what is in them inside.
- **Seasons** are read from titles such as "The Wire: Season 2" in a DVD Profiler file.
- **What you sold, gave away or lost** here is left out, so an old list doesn't bring it back.
- **What you paid** is kept as a number, without its currency.
- **Where it is** becomes a [place](places.md). Write `Study > Shelf 2` for one place inside another. A text that is too long for a name stands whole in the note of its place.
- **Tags and extra shelves** become [lists](lists.md) of your own, unless you untick that. A tag with the name of a list you have goes in that one, so others see it there if you shared that list.

## Covers and missing details

Leave **Look up covers and missing details afterwards** ticked, and HoardStuff asks its [sources](lookups.md) about each new thing. It takes a few seconds for each, so a long list can take hours. That goes on by itself while the server runs. What the file says stays as it is.

A book or album without an ISBN or barcode only gets a cover and what is true of every edition, because its title alone doesn't say which one you have.

## You and this book

What you read, when, your rating and your review come along, and only you see them. They stand on the thing's own page under **You and this book**, where you can also fill them in yourself: how far you are, when you started and finished, and what you think of it. Films, board games and video games have the same. Everyone who can see a thing can keep their own.

A newer file replaces your rating, review and dates with what it says.
