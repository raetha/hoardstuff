# Linking accounts

Do you also keep track of your books, films, comics, records or LEGO sets at another service? Link your account there to a collection, and HoardStuff knows how far you are, when you read or watched something and how you rated it. Open the collection and choose **Sync**.

| Service | For | What it does |
| --- | --- | --- |
| [Hardcover](https://hardcover.app) | Books | Status, progress, reading dates and ratings, both ways |
| [Trakt](https://trakt.tv) | Films and series | Marks what you have as watched, with the date and your rating, and puts it in your collection there |
| [Metron](https://metron.cloud) | Comics | The comics you have, the days you read them and your ratings, both ways |
| [Discogs](https://www.discogs.com) | Music | The records you have and your ratings, both ways, by folder if you like |
| [Rebrickable](https://rebrickable.com) | LEGO sets | The sets you have, both ways, by set list if you like |
| [Brickset](https://brickset.com) | LEGO sets | The sets you have and your ratings, both ways |
| [Simkl](https://simkl.com) | Films and series | Marks what you have as watched, with the date and your rating. Nothing is changed there |

Not sure which one? [Choosing a service](comparing.md) has them side by side.

Goodreads lets no other app sync. [Bring in its file](importing.md) instead.

The Marvel Comics app, Marvel Unlimited and DC Universe Infinite let no other program see your library either, and have no file to take out. [Add those comics by name](adding.md#comics), as **Digital**.

LEGO has no way for other programs to see the sets in your LEGO account, and no file to take out. See [LEGO sets](#lego-sets) for what does work.

## Sync a collection

1. Choose **Link**, then the button that opens the service. Sign in there, say yes, and come back. HoardStuff never sees your password. Three services work [a little differently](#what-each-service-asks-of-you).
2. Choose [how to sync](#ways-to-sync).
3. Say what to add from there: only what is marked as owned, everything except what you just want, or nothing. Not every service asks this.
4. Choose **Start**. HoardStuff begins within a minute or two.

Only that collection syncs. To sync another one, open it and choose **Sync** there: you don't sign in again. What is new at the service goes to one collection, and the page says which. A thing you already have in a collection that syncs with nothing is not added a second time.

One collection can sync with several services, such as your films with both Trakt and Simkl. Everything is in it once, with the dates from both. If they rate a film differently, the last change counts, and the first time the service you link last. You can also keep a collection for each service: then the same film can be in both.

When a service wants you to sign in again, choose **Link … again**. Your collections, choices and history stay as they were.

If linking or syncing doesn't work, the Sync page says why, and [the container's log](upkeep.md#when-something-goes-wrong) says more.

A collection that syncs shows the service's icon, on your home page and on its own page. A red mark on it means the service wants you to sign in again. Choose the icon to see how it went, to sync now, or to choose **Stop syncing**.

Trakt and Simkl know everything you ever watched, also what you don't have. A film or series you only watched is never added here.

## What each service asks of you

You never have to register an app. Where a service wants that, whoever runs the server does it once, for everyone.

| Service | What you do | What whoever runs the server does first |
| --- | --- | --- |
| Trakt, Simkl, Hardcover | Sign in there and say yes | Nothing |
| Discogs | Sign in there and say yes | Enters [a Discogs key](keys.md#discogs) |
| Rebrickable | Enter your username and password there, once | Enters [a Rebrickable key](keys.md#rebrickable) |
| Brickset | Enter your username and password there, once | Enters [a Brickset key](keys.md#brickset) |
| Metron | Make a token there and paste it, once | Nothing |

- **Trakt, Simkl and Hardcover** show a short code, usually filled in already. Check that it is the same as the one in HoardStuff. You can also enter it on another device.
- **Rebrickable and Brickset** have no page where you can say yes, so HoardStuff needs your password [once](#lego-sets).
- **Metron** has no such page either, but lets you make a token, so it never needs your password here.
- **No key on the server yet?** The Sync page says so. You can wait for it, or link with a key of your own.

## Ways to sync

The Sync page says for each service what HoardStuff reads there and what it changes, before you link anything.

- **Once** brings in what is there now. After that the collection doesn't sync, and shows no icon. You can do it again whenever you like: what you removed here in the meantime isn't added again.
- **Every hour, from there to here** keeps bringing in what is new. Nothing is changed at the service. This is what is chosen when you start.
- **Every hour, both ways** also changes things there. Simkl doesn't have this one.

You can change your mind on the same page at any time. What went to the service before stays there.

## Series

HoardStuff looks at the seasons in each of your sets, so [say which ones it has](adding.md#seasons-of-a-series). A set without seasons is left alone.

- A set is **Watched** once you saw every episode of all its seasons, and **Watching** once you saw some. Specials don't count.
- The date is the day you saw the last of it. Seeing an episode again later doesn't add another.
- A set you marked as watched yourself stays that way, also when the service only knows of a few episodes.
- Your rating of a season goes on a set with just that season. Your rating of the series goes on a set with all of them. Simkl only rates whole series.
- Trakt gets the seasons you have, whichever sets they are in. Seasons that are only in your collection there are added here as one set, if you chose to add what is owned.
- A set is matched by its TMDB number, or else by its title. Only sets with a TMDB number can go to Trakt.
- Simkl keeps anime on a list of its own, which isn't read yet.

## Trakt

Trakt keeps a physical and a digital library. In 2026 it announced two rules for them, and says little about when they apply:

- **A disc needs a format and a resolution,** or it doesn't count as one. HoardStuff sends both for Blu-ray and 4K. A DVD's resolution depends on where it is from, which HoardStuff reads from its barcode, or from its region if that is just 1. So fill in the format, and scan DVDs or type in their barcode. What you fill in later is sent too.
- **A free account holds 100 things on disc** and 1,000 digital ones. Once Trakt takes no more, the Sync page says how many of yours didn't fit. What you watched still comes in, and HoardStuff tries again every hour, in case you made room.

## Metron

Metron asks for a token, which you [make on your page there](keys.md#metron). HoardStuff keeps it apart from the one for looking things up, but you can use the same one for both.

- It keeps whole stars, so four and a half here is four there. Yours stays as it is.
- It has no room for how far you are in a comic, or for a read without a day. Those stay here.
- HoardStuff only adds to your collection there. A changed number of copies or a date you take out isn't changed there.
- What you paid, places and notes are never sent.

## Discogs

Once whoever runs your server entered [a Discogs key](keys.md#discogs), choose **Link Discogs** and say yes there. Discogs brings you back by itself. If it shows you a code instead, enter that on the Sync page. Without a key on the server, you can make a personal access token at Discogs and paste it: [the steps](keys.md#discogs).

- **Folders:** you link your account once. Then each of your collections can sync with one folder, or with every folder. What is new in a folder is added to its own collection, and the rest to the collection that syncs with every folder. What you add here goes in the collection's folder there, or in Uncategorized.
- Moving a record to another folder or collection isn't followed on the other side.
- Discogs has many pressings with the same barcode. HoardStuff only adds a record there when it is sure which one it is. If one doesn't show up, find it at Discogs when you add it here: **Search Discogs too**.
- It keeps whole stars, so four and a half here is four there. Yours stays as it is.
- Grades and notes from Discogs come along when a record is first added here. Yours are never sent.

## LEGO sets

The sets you added to your LEGO account, on LEGO's site or in its apps, can't be read by other programs. Adding a set there doesn't bring it here. [Scan the box or type its number](adding.md) here instead. If your sets are at Rebrickable or Brickset, link that.

Neither has a page of its own where you can say yes, so both want your username and password there. HoardStuff uses your password once, to get a pass from the service, and doesn't keep it. The pass works until you change your password there. They also want a key ([Rebrickable's](keys.md#rebrickable), [Brickset's](keys.md#brickset)). One from whoever runs the server does for everyone, and without that you can enter your own.

- A set is known by its number, so two sets with the same name stay apart. A set here without a number isn't sent.
- HoardStuff only adds sets there. A changed number of copies, or a set you remove, isn't changed there.
- What you paid, places and notes are never sent.
- **Rebrickable:** each of your collections can sync with one set list, or with every list. HoardStuff takes everything on a list as something you have. If you keep a list of sets you only want, choose the list with your own sets. It has no ratings.
- **Brickset:** what you only want there isn't added here. It keeps whole stars, so four and a half here is four there. Yours stays as it is. Notes come along when a set is first added here.
- **Brickset answers 100 questions a day** for each key. Syncing takes 24 of those, or more if you have over 500 sets, and each set that goes there takes one. So a large collection goes there over several days, and looking sets up with the same key can stop for the rest of a day. Everyone who uses the server's key shares those 100, so with three or more people syncing, or a lot of sets, choose **Use a key of your own** when you link. Rebrickable has no such limit.

## What happens

- **The first time,** what the service says counts where the two differ. What it doesn't have is filled in from here.
- **After that,** the latest change counts, wherever you made it. If both changed the same thing within the hour, HoardStuff's stands.
- **Only your side of a thing** goes there, never where it is, what you paid, your notes, or anything about the people you share with.
- **Things here** that you said something about are put on your list there, if the service knows their ISBN. Metron, Discogs, Trakt, Rebrickable and Brickset get everything in the collection that is yours.
- **Taking something away** on one side doesn't take it away on the other, and it isn't added again.

In a shared collection, each person links their own account. Nobody else can use it or see that you did, and a public page doesn't show the icon either.

**Your account → Linked accounts** lists every account and the collections it is for. **Unlink** there stops all of them and forgets the way in. Everything stays as it is on both sides. [Privacy](privacy.md#accounts-you-link) lists exactly what is read, sent and kept.

HoardStuff uses Trakt but is not endorsed or certified by Trakt.

This application uses Discogs' API but is not affiliated with, sponsored or endorsed by Discogs. ‘Discogs’ is a trademark of Zink Media, LLC.
