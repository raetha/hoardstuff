# Export your collections

What you put in is yours to take out: to keep a copy, to work with in a spreadsheet, or to move to another program.

Open a collection and choose **Export**, or choose **Export your collections** on your account page for several at once. Pick the kind of file, and download it.

| File | What you get | Good for |
| --- | --- | --- |
| **Excel** (XLSX) | A sheet for each collection, with a row for each thing and a column for each detail | Looking through it, sorting and adding up |
| **CSV** | The same rows as plain text. Several collections come as a zip file with one for each | Other trackers and any spreadsheet |
| **JSON** | Everything, also the history, what each source says and what your fields are | Another HoardStuff, other programs, and keeping |
| **YAML** | The same as JSON | Reading it yourself |
| **Goodreads list** | Only your books, as Goodreads writes them | The StoryGraph, LibraryThing, Hardcover, BookWyrm and other book trackers |

All of them have every detail, also the [fields you added yourself](types.md), when and where you got a thing, what you paid, what it is [worth](values.md), and [where it is](places.md).

What is in a [box set](adding.md#box-sets) has a row of its own, which names the box.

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
- People who only have a public link can't export.

So your own export can hold what you wouldn't tell everyone, such as where things are and what they cost. Think of that before you pass it on.

## Moving to another program

There is no file format that every collection program reads, so there are three ways out:

- **Books:** the Goodreads list. Most book trackers read it, since most people come from there. It only knows "read", "currently reading" and "to-read", so a book you said nothing about counts as to-read. It has no places, prices or fields of your own.
- **Another HoardStuff:** the JSON file, or the zip file with the pictures. Open the collection it should go in, then [bring in a whole list](importing.md). Your lists come along if you want. The history, loans, receipts and other files, and values of fields you added yourself stay in the export for now.
- **Anything else:** CSV, which most programs can match to their own columns.

For people who write programs: the JSON file is also [JSON-LD](https://json-ld.org/) and names what it can in the words of [schema.org](https://schema.org/), such as `isbn`, `author` and `numberOfPages`. YAML has the same names.

## Good to know

- In a CSV file, text that starts with `=`, `+`, `-` or `@` gets a `'` in front, so that a spreadsheet doesn't run it as a formula.
- Values in a field you have since removed aren't exported. Add the field again to get them.
- An export isn't a backup of your server: people, groups and settings aren't in it. For that, see [Updates and backups](upkeep.md).
