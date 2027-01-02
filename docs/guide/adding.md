# Adding things

To see whether you have something already, use the [scan button at the top of every page](phone.md). To add things of any type, [scan them](#scan-anything). To add to one collection, open it and choose **Add**. There is one box for everything: scan a barcode, or type a barcode, an ISBN, a title or a name.

## Scan anything

Choose **Add item** on your home page, or the scan button at the top of any page and then **Add it**. Scan one thing after another, whatever it is: HoardStuff works out which collection each belongs in, and puts it there. The list under it shows what was added, each with **Undo**.

It stops and asks when:

- **you have it already.** **One more copy** counts a second one, and **Add it separately** keeps it as a thing of its own. **Skip it** adds nothing.
- **several of your collections fit.** Pick one. Tick **Put everything of this type there from now on** to go through a pile without being asked each time.
- **it can't be told what it is for sure,** such as two films with the same name. Pick the right one.
- **you have no collection for it.** It says what shops call the thing, and [helps you start one](#when-there-is-no-collection-for-it).

Someone else's copy doesn't stop it: you are only told that they have it too. In a shared collection, what you scan is yours.

With a collection of card games, it also recognizes [a card held in front of the camera](#a-card-without-a-barcode), and always asks which printing it is.

Books, comics and music are known by their number. For anything else HoardStuff asks UPCitemdb what shops call it, which answers 100 questions a day for free. After that, add things in their own collection by name, or go on the next day.

### Something without a barcode

Hold a painting, a coin or a table in front of the camera and choose **No barcode: what is this?**, or take a photo of it under the box. HoardStuff says what it looks like and which of your collections it goes in. Your photo is then its picture, and you fill in the rest.

It knows some 40 kinds of things. It can be wrong, so you always choose where a thing goes, and **Put it somewhere else** has your other collections. Show the whole thing, close by and with good light. If it has a barcode, such as a book, scan that instead: the details are then filled in for you.

This works where whoever runs the server turned on [keywords from pictures](settings.md#keywords-from-pictures). The photo goes to your own server and nowhere else. It is deleted after a day, unless you add the thing or keep it for later.

### When there is no collection for it

- **You have no collection of that type:** choose the type, give the collection a name, and you are back at what you scanned.
- **Your server doesn't have that type:** if you run the server, **Turn on** or **Get** opens the type in the [marketplace](marketplace.md), and you come back to the scan from there. If you don't, **Ask for** it. Whoever runs the server sees that on their home page, and gets an email if the server sends any.
- **No type fits:** [make one of your own](types.md).

What you asked for, or chose to **Keep for later**, is under **Waiting** on the scanner's page. When its type has come, your home page tells you, and **Go on** takes you on from where you were.

## Scan a barcode

**With a phone:** choose **Scan with the camera** and hold a barcode in the frame. The picture is read on the phone and isn't sent anywhere. Browsers only show a page the live camera when HoardStuff is open [over https](https.md), or at `localhost`. At a plain `http://` address the button says **Scan with a photo** instead: take a picture of the barcode, and it is read from that.

**With a scanner:** a USB or Bluetooth scanner types the number and presses Enter, so it works in the box without any setup.

HoardStuff looks the number up and shows what it found:

- **Add** puts it on the shelf straight away. Its cover and last details follow within seconds. When a source can't be reached, the thing's page says so, and HoardStuff tries again by itself. **Try now** there does it at once.
- **Check first** opens the full form over the results, filled in, so you can change something before saving.
- **You already have this** marks what is in the collection already. **One more copy** counts a second one that is just the same, and **Add it separately** keeps it as a thing of its own.
- Cards, coins and stamps have a number beside the button, for when you hold several of the same. It starts at one. For one you have already, the button says **Add to the count**.
- **Sam has it in Film night** tells you about copies of other people, and those in your other collections, as far as you can see them. You can still add yours.

The results stay where they are after you add something, and its button says **Added**. So when you have two editions of a book, search once and add both.

Film and game databases don't know barcodes. For those, the barcode gives the product's name in the shops, and you pick the right title from what that finds.

A book's own barcode starts with 978 or 979. Older paperbacks often have a shop's barcode on the back, and their own inside the front cover.

If nobody knows the barcode, look for the thing by name from there. The barcode is kept and saved with what you pick. Did you scan it into the wrong collection? **Find the right collection for it** looks the same barcode up again for all of them, so you don't have to scan it twice.

### A card without a barcode

In a collection of card games, the camera also recognizes the card itself, if it is from Magic, Pokémon or Yu-Gi-Oh!. Choose **Scan with the camera** and hold the card upright, so that it about fills the frame. Your phone lays the few cards it could be beside yours, and lists the one that fits. If that takes long, **Show the closest cards** lists the most alike ones anyway.

Many cards came both plain and as a foil. Those have **Which finish?** beside **Add**, with only the finishes that printing came in, and a line that says how to know them from one another. Foil and regular copies are counted apart: **Add** makes it one more of the finish you choose when you have that already, and a new entry when you don't. Magic cards since 2014 say it themselves, with a star instead of a dot between the set and the language at the bottom left. When the camera can see that, the finish is picked already. You can leave it open and fill it in later. The price depends on it.

Many cards came both plain and as a foil. Those have **Which finish?** beside **Add**, with only the finishes that printing came in, and a line that says how to know them from one another. Foil and regular copies are counted apart: **Add** makes it one more of the finish you choose when you have that already, and a new entry when you don't. You can leave it open and fill it in later. The price depends on it.

The camera stays open while you choose. Once you add the card, hold up the next one, and so go through a deck card by card. When a card turns up again, the printing you already have comes first, and **Add to the count** makes it one more. Pick a [deck](decks.md) beside **and in the deck**, and each card goes in there as well. HoardStuff only looks for a new card once the last one is out of the frame. **Skip it and scan the next one** goes on without adding.

The same picture is often on several printings. For Magic and Pokémon, your phone then compares the whole card with a picture of each of them: the set's sign, the small print with the number and year, the border, the corners and the frame. It also reads the small print. When the set and number, or on older cards the year, can be read, those that don't fit are out of the way. When all of this agrees, the one or two printings it most likely is come first, with what told them apart. **Other printings** opens the rest. When they don't agree, all are listed, the likeliest first. For Yu-Gi-Oh!, choose **Printings** to pick the set by the code under the picture.

The first Magic sets have no sign: Alpha, Beta, Unlimited, Revised, Fourth and Fifth Edition, and Collectors' Edition. HoardStuff tells those by the border, the corners, the edge of the frame and the year, and says under each what to look for. Collectors' Edition and International Edition only differ on the back. Look closely before you choose, since these are worth very different amounts.

To keep a photo of your own card too, tick **Keep a photo of each card I scan** under the search box. See [each copy of a card](#each-copy-of-a-card).

Tap the picture of a match to see it as large as your screen, and hold your card beside it. Tap again to close it.

Fill the frame with the card and hold still for a moment, since the small print has to be sharp. A sleeve or a hard case is fine, as long as no lamp shines back from the small print. If the number can't be read through it, compare it with the ones listed.

It works best in even light. Shine on a foil card or its sleeve makes it harder: tilt it a little. A card in another language is often found too, since the picture is the same, but its details are the English ones. When a card isn't recognized, search for its name and number.

The first time, your server needs a few minutes to get the list of what all cards look like. It then gets a new one every week. That list only comes to servers with a collection of cards. It takes about 15 MB on the disk, and some 90 MB of memory once someone scans a card. **Data sources**, under Server settings, shows what it takes now. Without https, take a photo of the card instead.

### A comic's barcode

A comic has a small barcode beside the big one. The big one only says which series it is. The small one says which issue, which cover and which printing. A phone reads both, so keep both in the frame. A USB scanner may have to be told to read the small one: look for "add-on" or "supplemental" in its manual. When you type the number, type all 17 digits.

With only the 12 digits of the big one, you get a list of the series' issues to pick from. That needs [a Metron token](keys.md#metron).

## Scan a whole stack

Tick **Add it straight away when the barcode is a sure match**, then keep scanning. A phone's camera stays open for the next one. Anything that needs a choice waits for you. What you added today stands on a shelf at the bottom of the page.

In a shared collection, set **These belong to** once, and it goes on everything you add next. Once you have [places](places.md), **These go in** does the same for where you are putting the pile.

## Search by what you know

Type a title, a name, or both. To be more exact, open **Search by title, author, publisher or year** under the box. What it offers depends on the type: artist and label for music, director or actor for films, designer and publisher for board games, developer and publisher for video games, set number and theme for LEGO sets, game, set and number for cards. Results come from the [source for that type](lookups.md), and **More results** shows the next page.

For comics, type the series and the number, such as `Saga 12` or `Batman (2016) #50`. The year says which run you mean when a name was used more than once.

A book found by title can have hundreds of editions. Choose **Editions** to pick yours by publisher, year and ISBN. They open over the results: add as many as you have, then close them to go on.

A comic found by name can have several covers. Choose **Covers** and pick yours.

A video game that came out for several platforms has a **Platforms** button. Choose it and pick the one your copy is for, so that the year is right and you can look at one platform at a time. A scanned game gets its platform by itself when the shop's title names one.

## Seasons of a series

A series in the results has a **Seasons** button. Choose it and tick the seasons that are in your set: one for a season on its own, all of them for a complete series. When you scan a set whose name in the shops says which season it is, that is filled in for you.

To change it later, or for a series you type in yourself, fill in **Seasons in it** under **Edit**: `2`, `1-3` or `1-3, 5`. A `0` stands for specials.

The series' page then shows every season, which of your sets has it, and what is **missing**. That counts what one person owns, or what belongs to everyone: a friend's season 3 doesn't fill your gap. How many seasons there are comes from the [source](lookups.md), and goes up when a new one comes out. In a [search](finding.md), **Seasons** finds every series that isn't complete.

## Box sets

One box with several films, albums, books or games is one thing on your shelf, with everything that is in it inside. Add the box first, by its barcode or by hand. Then choose **It's a box set** on its page, and say what is in it:

- **Look it up** searches for each one, with its details and cover.
- **Type the titles**, one on each line. Their details are looked up in the next few minutes.
- **Put in what you have here already** takes things from the same collection.

Each of them has its own page, with your rating and how far you are, and can stand on your [lists](lists.md). Search, series and editions find it by itself, and say which box it is in. The shelf, the covers and the list show just the box.

Whose it is, where it is and how many you have go for the whole box. **Take it out of the box** makes something a thing of its own again. When you [remove](removing.md) a box, what is in it goes too, unless you tick **Keep what is in it**.

A box with all the seasons of one series needs none of this: tick its seasons instead.

## Fill it in by hand

Choose **Fill one in by hand**. Only the title is required. Things of a type you made yourself are always added this way, unless you chose a source for that type.

You can add your own picture, up to 12 MB, here or later on the thing's own page.

## Bring in a whole list

If you keep a list in another app, [bring in its file](importing.md) instead of typing everything again.

## Different editions and formats

Add each edition as its own thing: a paperback and a hardcover of The Hobbit have different ISBNs, pages and covers.

**Add another edition or format** on a thing's page starts a new one with the title, author and series filled in. Each thing's page lists its other editions, also those in other collections you can see.

HoardStuff knows two things are the same work by their title and first author, artist or maker. When that isn't enough, such as for a translation, open **Editions that don't match up** and put the two together. The same place takes apart two that only share a name.

## More than one copy

Copies that are the same are one thing with a number. Raise it with **One more just like it**, under **Another copy** on the thing's page, or set **Copies** under **Edit**. What you paid is for all of them together.

A copy that is signed, in another condition or in another place is best kept as a thing of its own:

- **Add one that differs** starts a new one with all the details and the cover filled in.
- **One of these 3 differs** takes one out of a number you already have, with its share of the price.

Do they turn out to be the same after all? Under **Other copies**, choose **Count it with this one**. The two become one thing with a number, and what they cost is added up. Pictures, files, tags, loans, lists and what each person said about them come along. When something differs, such as the condition or where they are, HoardStuff says what, and leaves both as they are. This works for copies of the same person in the same collection.

**Other copies** on a thing's page lists every copy you can see: yours, and those of people who share a collection with you, with whose each one is. What someone else paid, their notes and where they keep it stay [hidden](sharing.md), and you never hear of a copy in a collection you can't open.

HoardStuff takes two things for copies of each other by their ISBN, barcode or number at the source. Without those, title and maker have to be the same, and nothing else may differ, such as the format or the publisher.

### Each copy of a card

Of a card you have several of, you may want to know which one is the good one. A card's page lists all your copies of it, foil, graded and in other languages too, each with its condition, its notes and your own photo of it. The published picture stays the one you see first. Another printing, with another set or number, is another card with a page of its own.

- **Add a photo:** choose **Add a photo of this copy** on the card's page. Lay the card flat, with a little of the table around it. HoardStuff finds the card, cuts it out and straightens it. Drag a corner if it guessed wrong. Only the card is kept.
- **One of several:** when you have four that are counted together, the one in the photo gets a page of its own, for its condition and notes. The other three stay a number. Choose **All of them** if you'd rather not take one out.
- **While you scan:** tick **Keep a photo of each card I scan**. The card you add is then listed by itself, with its photo. If you add three at once, the other two are counted. Your phone remembers the tick.
- **Cards that aren't worth it**, such as lands, need none of this. They stay one entry with a number.

Everyone who can open the collection sees the photos, like other pictures. A public page doesn't show them. A copy with a photo of its own isn't counted together with others, since nobody could tell which of them is in the photo.

In the binder, all copies someone has of a card are one card with a number, such as **×4**. **List** shows each by itself. [Where they are](places.md#cards-in-several-boxes) is on the card's page too.

## Comics

Each issue is a thing of its own, and so is each cover you have of it. A collected edition is one thing, with **Paperback** or **Hardcover** as the format. So is a graphic novel: it belongs here rather than among your books, and is found by its ISBN all the same.

The series carries the year it began, such as **Batman (2016)**, so that two runs with one name stay apart. The **Series** view shows each in order.

For a digital comic, choose **Digital** and say which file or app it is in. If you have an issue both on paper and digital, add both: each one's page shows the other. Comics in an app such as Marvel's have to be added by name, since [it lets no other program in](linking.md).

A graded comic has room for the grade, who gave it and the number on its case.

## Ebooks and audiobooks

They go in with your other books, with **Ebook** or **Audiobook** as the format. That way one search and one page show every way you own a book. An ebook has room for the kind of file or the app it is in, such as EPUB or Kindle. An audiobook also has who reads it and how long it is.

To look at only your ebooks, choose the format at the top of the collection. If you would rather have them on a shelf of their own, make another collection of books for them: editions still find each other.
