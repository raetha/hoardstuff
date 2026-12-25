# Export your collections

What you put in is yours to take out: to keep a copy, to work with in a spreadsheet, or to move to another program.

## Take everything

Choose **Export your collections** on your account page, then **Download everything**. You get one zip file with every collection you can see, your [lists](lists.md) and [wish lists](wishes.md), your [places](places.md), all pictures, receipts and other files, and your own settings. This is the one to keep, or to move to another HoardStuff: you can [bring it back](#bring-an-export-back) at any time.

## Choose what you need

Open a collection and choose **Export**, or tick several under **Export your collections**. Pick the kind of file, and download it.

| File | What you get | Good for |
| --- | --- | --- |
| **Excel** (XLSX) | A sheet for each collection, with a row for each thing and a column for each detail | Looking through it, sorting and adding up |
| **CSV** | The same rows as plain text. Several collections come as a zip file with one for each | Other trackers and any spreadsheet |
| **JSON** | Everything, also the history, what each source says and what your fields are | Another HoardStuff, other programs, and keeping |
| **YAML** | The same as JSON | Reading it yourself |
| **Goodreads list** | Only your books, as Goodreads writes them | The StoryGraph, LibraryThing, Hardcover, BookWyrm and other book trackers |

All of them have every detail, also the [fields you added yourself](types.md), when and where you got a thing, what you paid, what it is [worth](values.md), and [where it is](places.md).

What is in a [box set](adding.md#box-sets) has a row of its own, which names the box. So does an expansion, which names its game under **Goes with**.

Tick **Add what was sold, given away or lost** to have [those things](removing.md) in it too, with when they went, to whom and for how much. The box shows once there are any.

Tick **Add covers and pictures** to get them too, in their largest size. The export is then a zip file with a `pictures` folder, and says which picture belongs to which thing. Pictures of spines are in there too.

Tick **Add receipts, rules and other files** to get [those](collections.md#keep-the-receipt-the-rules-and-other-files) in a `files` folder. Without it, JSON and YAML only list their names.

## Only your own things

When you share collections with family or friends, choose **Only my own things**. You get everything that belongs to you, from your own collections and from those others shared with you, with all that is known about it. That way each person in a group can take their part along when the group moves on.

Things without a name on them, in a collection that belongs to all of you, aren't in it. Whoever manages that collection can export those.

## What is in it

An export holds what you can see yourself, and no more:

- In a collection that someone shared with you, you get the basics: titles, makers, editions, condition and other details. What a thing cost, when and where it was bought, its notes, private files such as the receipt, and any [private fields](types.md) are there only when it's yours or you manage the collection. The pages [show the same](sharing.md). History is only there for things you can change.
- Where a thing is shows only if it's your place or your family's. When you export a friend's collection, places are left out.
- [Loans](lending.md), with who has or had a thing, are there for whoever sees them on its page. Excel and CSV have only who has it now.
- How far you are, your rating, your review and the names of [your lists](lists.md) are in your own export only, never in someone else's.
- What others mark as a gift on your wish list is never in it, and you aren't told that it was left out.
- People who only have a public link can't export.

So your own export can hold what you wouldn't tell everyone, such as where things are and what they cost. Think of that before you pass it on.

## Bring an export back

Choose **Bring an export back** on your account page, or on the first page of a new server, and choose the zip or JSON file. You see each collection in it and pick where it goes: a new collection, one you have, or nowhere. It then works in the background, and the page says how far it is.

Everything in the file comes back, except for what is named at the end: details and what your sources said, your own fields and types, prices, places with their notes and labels, box sets, [loans](lending.md), the history, pictures, spines, receipts and other files, what you sold or gave away, your ratings and reading dates, lists and wish lists. The dates on which you added things stay as they were.

- **Nothing comes twice.** What you have already is recognised, and only gets what it lacks. So you can bring an export back to undo a mistake, or do it again when something went wrong halfway. What you sold, gave away or lost since stays that way.
- **Sharing** isn't turned on by itself. If people or groups with the same names are here, you can tick **Share new collections and lists as they were**. Public links are always new.
- **Things of other people** keep their owner if that person is in the collection here. Otherwise they are yours until you say otherwise, and you are told how many.
- **In a collection that isn't yours** you can do what you always can: add your own things if you may add, and get back your ratings and dates if you may only look.
- **Your settings** come along with **Download everything**: your theme, language, time zone and clock, how you arranged your home page, and which emails you turned off. Untick **Bring your own settings back too** if you don't want them. What you chose here already stays.
- **[Tags](tags.md)** come back, unless something else of yours has that code by now.
- **Printed labels** open the same places again, unless a place with that name was here already: that one keeps its own label.
- **Without the pictures,** from a JSON file alone, covers that came from a source are looked up again. You can bring in the zip file later to add the rest.
- **How large it can be:** up to 4 GB, if the server's disk has room. A proxy in front of HoardStuff can have a lower limit: 210 MB in [our examples](internet.md), and 100 MB with Cloudflare. For a larger file, use an address that goes around the proxy, raise its limit for a while, or export a few collections at a time.

Left behind are your password and how you sign in, what was in the bin, who added what to a list, links to accounts at other services, requests to borrow, and market prices, which are looked up again.

## Moving to another program

There is no file format that every collection program reads, so there are three ways out:

- **Books:** the Goodreads list. Most book trackers read it, since most people come from there. It only knows "read", "currently reading" and "to-read", so a book you said nothing about counts as to-read. It has no places, prices or fields of your own.
- **Another HoardStuff:** [take everything](#take-everything) here and [bring it back](#bring-an-export-back) there.
- **Anything else:** CSV, which most programs can match to their own columns.

For people who write programs: the JSON file is also [JSON-LD](https://json-ld.org/) and names what it can in the words of [schema.org](https://schema.org/), such as `isbn`, `author` and `numberOfPages`. YAML has the same names.

## Good to know

- In a CSV file, text that starts with `=`, `+`, `-` or `@` gets a `'` in front, so that a spreadsheet doesn't run it as a formula.
- Values in a field you have since removed aren't exported. Add the field again to get them.
- An export isn't a backup of your server: people, groups and the server's settings aren't in it. For that, see [Updates and backups](upkeep.md).
