# Privacy

Last changed on 2 January 2027.

HoardStuff is software that people run on their own servers. **Its makers don't run those servers, and nothing you put in one is sent to them.** There are no statistics, no ads and no trackers in it.

Whoever runs the server you use decides who gets in and how long things are kept. In this page that is *your server's owner*. In many homes that is you. Ask them first about anything concerning your data, since only they can reach it.

This page says what the software itself keeps and sends. It is about HoardStuff as published at [github.com/raetha/hoardstuff](https://github.com/raetha/hoardstuff) and about this website. A server's owner can add plugins or change the software, and is responsible for what those do.

## What your server keeps

| What | Why | How long |
| --- | --- | --- |
| Your username, the name others see, the theme, language, time zone and clock you picked, how you arranged your home page, and your password as a hash that can't be turned back | To let you in | As long as your account exists |
| The name of someone in your family who doesn't sign in, such as a small child, and which things are theirs. No address or password | To say whose things are | Until someone who manages the family, or your server's owner, deletes them |
| Your email address | To sign you in, to get you a new password, to tell you when how you sign in was changed, and to write to you about loans and invitations unless you turn that off | Until you change it or delete your account |
| Which emails you don't want | To not send them | Until you turn them on again |
| An authenticator key, passkeys and hashes of recovery codes, if you use them | Two-step sign-in | Until you remove or use them |
| Accounts you sign in with, at Authentik, Google or another service: which service, a hash of its number for you, your address or username there, and when you last used it | To let you in with it | Until you unlink it |
| The devices you are signed in on: browser, system, IP address, when first and last used | To keep you signed in, and to show you where you are | Until you sign out there. After 60 days without use it no longer counts, and it is removed the next time you sign in |
| Tokens that you made for other programs: the name you gave each, a hash of it that can't be turned back, what it may do, when it was made and ends, and when and from which IP address it was last used | To let those programs in as you, and to show you which there are | Until you remove it. One that has ended no longer works, and stays in the list until you remove it |
| Your collections: what is in them, places and the code on each place's label, the codes of the tags you put on things and places, prices, what things are worth, notes and pictures | That is what HoardStuff is for | Until you delete them. What you remove waits in a bin for 30 days first, unless you delete it there sooner. A picture you take away from a thing is kept for 30 days too |
| What changed on your things: what each detail was before and after, prices, notes and places included, who did it and when. Files, codes and loans count too. For you alone also what you put in lists and on wish lists, the places you added, changed or deleted, and what you said about reading or watching something | So that you can see it and undo it | A year, unless your server's owner chose another time, or until the thing is deleted. What you clear, such as a note, stays in there until then |
| Receipts, rules and other files you add to a thing, with the name they had. Photos lose the place where they were taken | To keep them with it | Until 30 days after you remove the file, or until the thing is deleted. One you added to someone else's thing stays there without your name |
| What you sold, gave away or lost: when, who has it now and what you got for it, if you fill that in | To remember where things went | Until you delete them, in the same way |
| Your side of a thing: whether and when you read or watched it, your rating and review | To show it to you | Until you clear it or the thing is deleted |
| Your favorites and lists: their names, what you wrote about them, what is in them, who you share them with, and who of them can add things | To group things, and show them to others if you want | Until you delete them |
| What you added to someone else's list, and that it was you | To show it there | Until you or the list's owner takes it out, the list is deleted, or your account is |
| What you lent and borrowed: the thing, who has it, the dates, and your note. The borrower can be someone without an account, by the name you type | To know who has what | Until you delete the loan or the thing. What the loan said then stays with the changes above |
| What you asked to borrow, your message and the answer | To pass it on to the thing's owner | Until you take it back or put the answer away |
| Your wish lists: what is on them, your notes, pictures, links to shops with their prices, and who you share them with | To show them to you and to those you choose | Until you delete the list, or 30 days after you remove a wish or replace its picture. A price that the shop no longer confirms goes after 30 days |
| What you marked as a gift on someone else's wish list, with your account, or the name you typed if you have none | So that nobody else gives the same | Until you take it back, or 30 days after the wish is removed |
| Keys of your own for looking things up, and the way in to accounts you linked | To ask those services | Until you remove or unlink them |
| Files you bring in, a complete export of yours included | To show what is in them first, and to bring it in | Until you finish or stop, and about a day at most |
| Market prices of your things, from which service, and whose key they were asked with | To show what things are worth, and from when that is | Until there is a newer one, or the thing changes. What your own key gave goes when you remove that key |
| Answers from lookup sources | To not ask twice | A day, and six hours for Discogs |
| What a source lists in the series you have things of, or in the card sets, comics, LEGO themes and artists you asked about, and what you left out of it | To show what is missing | Until nothing of it is left in the collection. If you left something out, until the collection is deleted |
| Which game an expansion goes with, what a source lists as made for a game of yours, and what you left out of that | To show expansions with their game, and what is missing | Until the game or the expansion is deleted |
| What you scanned and kept for later: its barcode or your photo, its name, and the type of collection it needs. Administrators see that you asked for a type, not what you scanned | To add it once there is a collection for it | Until you add it or stop keeping it. A photo that you didn't keep goes after a day |
| If your server's owner turned on keywords from pictures: what was recognized in the pictures of your things, the numbers it was worked out from, and which keywords someone took away | To find things by what is in their pictures | Until the picture or the thing is deleted |
| Your decks of cards: their names, what you wrote about them, where they are, and which cards are in them | To show them to you and to those you share the collection with | Until you delete the deck or the collection |
| If your server's owner turned on About the makers: what Wikidata says about the writers, musicians, directors and artists in the collections here, such as when they were born. Not whose collections | To show it with your things, and their birthdays | 180 days, unless it is asked for again |
| Your coin and stamp books: which ones, what you wrote in your own, and which places you left out | To show what is missing | Until you delete the book or the collection |

The server's log has each sign-in and each wrong password, with the username and IP address. It also has when someone links or unlinks an account elsewhere and each sync, with the username, the service and how many things there were, but not which. Wrong passwords are also counted for 15 minutes, to stop someone guessing. The server's owner can choose to log every page as well. How long logs are kept is up to them.

**Backups** hold all of this. By itself, the server makes one a day and keeps the last seven, and its owner can change that or keep copies elsewhere. So what you delete, your account included, is still in the backups until newer ones take their place, and comes back if the owner puts such a backup back. A downloaded backup can be locked with a password.

Your browser keeps a cookie that signs you in, one that protects forms, and one choice you make on the page for adding things. If you ask for an [offline copy](phone.md) on a device, that browser also keeps a list of the things you can see, without places, prices, notes or loans. It stays on the device, and goes when you delete it or sign out. If the device was signed out from elsewhere, it goes the next time it reaches the server, or when HoardStuff is opened there after 30 days without reaching it.

If you mark a gift on a public wish list without an account, a cookie remembers that it was you, so that you can take it back. None of them are for following you.

## Who sees it

- **Other people on your server** can see your name. Someone who doesn't sign in, such as a child, can only be picked by people in their family, but their name is beside their things for everyone who sees those in a collection. They see a collection only when you share it, and never your side of a thing. Your favorites and lists are yours alone until you share one, and a shared list shows only what is yours to show. What you add to someone else's list shows to everyone they share it with, now or later, by the same rule, and people with an account see that you added it. What a thing cost, what it is worth, where you got it, its notes, who borrowed it, whom it went to, and its receipt or other files show only to its owner and those who manage the collection, or to everyone who adds to it if the thing belongs to all of you. You can choose to show a file to everyone who sees the thing there. A borrower with an account sees what they have, and others you share with see only that it is lent out. Those who can change a thing see what others changed on it, but not prices or notes from before it was theirs. [Sharing](sharing.md) and [Places](places.md) say who sees what.
- **Programs you made a token for** see all that you see, and so does whoever has the token. The same goes for an app that you let in. They only change things if you said so. What a program was told after it changed something is kept for up to 30 days, so that nothing is done twice when a connection breaks. What they do with it is up to them.
- **Whoever you share a wish list with** sees everything on it, and what others marked as a gift, with their names. The person whose list it is isn't shown those marks. With a public link that is anyone who has the link.
- **Anyone with a public link** you make, to a collection or a list, sees titles, makers, covers, spines and the type's details, until you stop the link. They also see your name, and what you wrote about the list. They never see files.
- **Your server's owner** sees your email address on the page for accounts. They have no page that opens your collections, but can read the database and the files, and download backups. They can also delete your account. Keys and linked accounts are in there without encryption of their own, so use a server whose owner you trust.

## What your server sends

Your server only contacts others for what you or its owner use. They see the server's IP address, and that it is HoardStuff asking.

**Looking things up.** The barcode, title, name or number being looked up goes to the source for that type, without your name. When you scan something without saying what it is, its barcode goes to the sources for the types you collect, and to UPCitemdb, until one knows it. These are the sources: Open Library, Google Books, MusicBrainz, the Cover Art Archive, Discogs, TMDB, BoardGameGeek, IGDB (through Twitch), Metron, the Grand Comics Database, Brickset, Scryfall, TCGdex, YGOPRODeck, Wikidata and UPCitemdb. Rebrickable only sends its whole list of LEGO sets, and isn't told what you look for. For a game, its title, year or number goes there too, to see which expansions there are. For a series, its name goes there too, with the titles, makers and numbers of a few things you have of it, to see what else is in it. The same goes for a set of cards, a run of comics or an artist, but only once you ask what is missing from it. If you linked a Hardcover account, the names of your series of books are asked for there too, as you. This happens when you search, when you bring in a list, when something you add is in a series, and now and then to see whether anything has changed. For an album, its MusicBrainz number also goes to the Internet Archive, which keeps the Cover Art Archive's pictures, to see whether there is one of its spine. A source that needs a key can tell whose key it is. If your server's owner filled in a contact address for lookups, that goes along too.

**Recognizing cards.** When you hold a card in front of the camera, your phone turns its picture into a short code that says roughly where it is light, dark and coloured. It makes some forty of them, for the places where the card's edges could be. Only those codes go to your server, which compares them with a list and keeps them for ten minutes at most. The picture stays on your phone, unless you tick **Keep a photo of each card I scan**: your phone then cuts out the card, and that part goes to your server when you add it, and to nobody else. For up to twenty cards that it could be, and for the printings of the one it is, your phone loads a picture of each from Scryfall or TCGdex, as it does for any search result, and compares them itself. So those two see your phone's IP address, and which cards look a little like yours, but not the page you are on. Your phone also reads the small print itself, with a text reader that comes from your own server. It then tells your server which printings that leaves, what on the card showed it, and whether it is a foil. What it read isn't sent. If there is a collection of cards on your server, it downloads that list from GitHub about every week. GitHub sees your server's IP address, and that it is HoardStuff asking, but nothing about your cards. The source of a card that looks like yours is then asked for its details, as for any other lookup.

**About the makers.** If your server's owner turns this on, your server asks Wikidata about the writers, musicians, directors and artists in everyone's collections, by name, a few at a time. It doesn't say who has something of them, or what. The links to Wikipedia and Wikidata send nothing until someone follows one.

**Market prices.** Your server asks Scryfall, TCGdex and YGOPRODeck about your Magic, Pokémon and Yu-Gi-Oh! cards, by their number for the card. Only with a key that you enter yourself, it asks PriceCharting about your video games (barcode, or title and platform), BrickEconomy about your LEGO sets (set number) and Numista about your coins (its number for the coin). It does so when you add or change one, and then every one to thirty days, depending on the service. Those with a key can tell whose it is. None of them is told your name or how many you have. When a price is in another currency, your server gets the day's exchange rates from the European Central Bank, which learns nothing about your things.

Covers in search results, and of what is missing from a series, are loaded by your own browser, so those sources see your IP address. Once you add something, its cover comes from your server.

**What a thing is.** Where your server's owner turned on keywords from pictures, you can take a photo of a thing without a barcode in the scanner. Your phone sends that photo to your server when you press the button, and not before. The server recognizes it by itself, and nobody else gets it. To see whether a type of collection is missing for it, your server looks in the marketplace's list that it has already.

**Keywords from pictures.** If your server's owner turns this on, the server downloads a model from Google once, and again when an update brings another one or they choose another size. It then looks at pictures by itself: no picture, and nothing about your things, goes to Google or anyone else. If they also turn on searching pictures for any phrase, a second part of the model and its list of words are downloaded from Google too. What you search for stays on the server. It keeps the numbers that it worked out from a phrase for 30 days, without the phrase or who searched for it.

**New versions.** Once a day your server gets a list from GitHub of what the [marketplace](marketplace.md) has, and the packages that are new. It says which version of HoardStuff asks, and nothing about your server or what is on it. Your server's owner can turn that off.

**Email.** If your server's owner set it up, emails to you go through the mail service they chose, or a Google account of theirs, and that service can read them. They have your address, your name and username here, and a link or what was changed, with the device and IP address it was changed from. Emails about loans and invitations also have the name of the other person, the thing or the group, the days, and the message that came with a request or an answer. You choose which of those you get. An address that you typed gets one email to confirm it, without your name. If the owner connected a Google account, the server keeps its address and a key that can send email from it. That key can't read the account's email or anything else in it, and it is deleted when they disconnect the account.

**Shops.** When you add a link to a shop to a wish list, your server opens that page for the name, picture and price. It never does that at Amazon. If it found a price, it looks again about every three days while the wish is open. It doesn't say who you are. The links to Amazon, eBay and other shops, on wishes and on your things, send nothing until someone follows one, and then the shop gets that person's own visit, without the address of the page they came from.

**Signing in with another account.** If you use Google or a service your server's owner chose, it learns that you sign in to this server, and when. HoardStuff asks it for your name, username and email address, to recognise you and to fill in a new account. It keeps no access to your account there.

**Certificates.** If your server's owner turns on Let's Encrypt, it is told the server's address on the internet. Certificates are public.

**Accounts you link** are next. Nothing happens there until you link one yourself.

## Accounts you link

You approve HoardStuff at the service itself, or give it a key, and it doesn't see your password there. Discogs is told your server's address, to send you back to it. With Discogs, Rebrickable and Brickset, your server's owner may have entered a key for everyone. The service then knows that whoever it gave that key to runs the program you link. Rebrickable and Brickset are the exception, since they have no other way: your server sends your username and password to the service once, over an encrypted connection, to get a pass. It never saves the password or writes it in a log. You choose which of your collections sync with it. While at least one does, your server asks the service for changes about every hour. While none does, it asks nothing.

| Service | Read from there | Sent there |
| --- | --- | --- |
| **Trakt** | Your username, the films and series in your collection, what you watched and when, and your ratings | If you choose both ways for a collection, the films and seasons in it that are yours or belong to everyone who shares it: their TMDB or IMDb number, the numbers of the seasons, the date you got them, the kind of disc and its resolution |
| **Simkl** | Your name, your lists of films and series, what you watched and when, and your ratings | Nothing |
| **Hardcover** | Your username and your books with status, dates, progress, ratings, reviews and notes | If you choose both ways for a collection, the books in it that you have said something about: ISBN, status, dates, progress and rating |
| **Metron** | Your username and the comics in your collection with when you read them, your ratings, and their grade | If you choose both ways for a collection, the comics in it that are yours or belong to everyone who shares it: the issue, how many copies, whether it is digital, the days you read it and your rating. Its barcode, or series and number, is asked for to find it there |
| **Discogs** | Your username, your folders, and the records in your collection with their folder, your ratings, grades and notes | If you choose both ways for a collection, the records in it that are yours or belong to everyone who shares it: the release, how many copies, the folder you chose, and your rating. Its barcode, or artist and catalogue number, is asked for to find it there |
| **Rebrickable** | Your username, your set lists, and the sets in them with how many you have | If you choose both ways for a collection, the sets in it that are yours or belong to everyone who shares it: the set's number, how many, and the set list you chose |
| **Brickset** | The sets you own, with how many, your ratings and notes | If you choose both ways for a collection, the sets in it that are yours or belong to everyone who shares it: the set's number, how many, and your rating |

The service gives your whole list, whichever collections sync, and never hears about the collections that don't.

**What is kept:** your username there, the way in, which collections sync, and what the service says about things in those. With Trakt, Hardcover, Metron, Discogs, Rebrickable or Brickset you also choose whether things from there are added to a collection here. With Discogs and Rebrickable, the names of your folders or set lists are kept too, for you to choose from. What they say about anything you neither have here nor add is not kept. Simkl asks apps to remember its lists instead of fetching them again and again, so your server keeps all your films and series from there, with how many episodes of each season you watched, while it is linked.

**To stop** for one collection, open it and choose **Sync**, then **Stop syncing**. To stop altogether, open **Your account → Linked accounts** and choose **Unlink**. The way in, your username there and any remembered lists are deleted straight away. Your dates, ratings and other changes to your own things stay, with the numbers those things have at the service, and what was sent there stays there. You can also take away HoardStuff's access in your account at the service, and remove things there.

What these services do with your data is in their own privacy policies.

HoardStuff uses Trakt but is not endorsed or certified by Trakt.

## See, take or delete your data

- **See and take it:** it is all on your own pages, and [Export](export.md) gives you your collections as files.
- **Correct it:** change your things and your account at any time.
- **Delete it:** delete things and collections yourself (choose **Delete now** in [the bin](removing.md) if you don't want to wait 30 days), clear what you said about a thing, unlink accounts and remove sign-in methods. **Your account → Delete your account** removes you and everything that is yours at once, also what is in the bin or was sold: see [what goes and what stays](signing-in.md#delete-your-account). What you added to other people's things stays without your name, and your things stay in a family's collection only if you leave them to someone there. If you still have something you borrowed, its owner keeps your name with it until it is back. The sign-in log and backups aren't changed by it: copies can stay there for as long as your server's owner keeps those.

HoardStuff's makers can't do any of this for you, because they have none of it.

## This website

This website and its demo set no cookies and count no visitors. Nothing you type in the demo leaves your browser. The site is hosted by GitHub Pages, and [GitHub logs visitors' IP addresses](https://docs.github.com/en/pages/getting-started-with-github-pages/what-is-github-pages) for security. What you write in an issue on GitHub is public.

## Changes and questions

When HoardStuff starts to keep or send something else, this page changes with it. [Its history](https://github.com/raetha/hoardstuff/commits/dev/docs/guide/privacy.md) shows every change.

For questions about HoardStuff itself, [open an issue on GitHub](https://github.com/raetha/hoardstuff/issues). Issues are public, so leave personal details out.
