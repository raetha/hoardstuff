# Where details come from

| Collection | Without a key | With a key |
| --- | --- | --- |
| Books | Open Library, then Google Books | More [Google Books](keys.md#google-books) requests |
| Music | MusicBrainz and the Cover Art Archive, which also has some [spines](collections.md#show-the-real-spine) | [Discogs](keys.md#discogs): pressings that MusicBrainz doesn't have; free, see [below](#music) |
| DVDs and Blu-rays | Wikidata: facts, no posters | [TMDB](keys.md#tmdb): posters and more; free for personal use |
| Comics | Grand Comics Database: facts, no covers, 30 requests an hour | [Metron](keys.md#metron): covers, variants, characters and full barcodes; free, see [below](#comics) |
| Board games | Wikidata: facts, no box art | [BoardGameGeek](keys.md#boardgamegeek): box art, complexity, mechanics; it approves each application |
| Video games | Wikidata: facts, no box art | [IGDB](keys.md#igdb): box art, series, summary; free for personal use |
| LEGO sets | [Rebrickable](https://rebrickable.com): picture, theme, pieces, minifigures | [Brickset](keys.md#brickset): barcode, age, larger pictures; free for 100 lookups a day |
| Card games | [Scryfall](https://scryfall.com) for Magic, [TCGdex](https://tcgdex.dev) for Pokémon, [YGOPRODeck](https://ygoprodeck.com) for Yu-Gi-Oh! | |
| Sports cards, coins, stamps, art, jewelry | Nothing: you fill these in yourself | |
| Any barcode | UPCitemdb, 100 lookups a day | |

What things are worth comes from other places: see [market prices](values.md#market-prices).

Film and game databases don't know barcodes, so those are looked up as a product first, and you pick the right one from the titles found.

## Add a key

[Getting keys](keys.md) has the steps for each source, for people who have never done this.

Whoever runs the server pastes keys under **Data sources**, which is in **Your account** and in **Server settings**. They work for everyone on the server.

Everyone can open that page. It lists every source by the type it is for, also those that need no key, and says what each one gives and whether it is on.

Three services want each person to use a key of their own: those that say [what things are worth](values.md#market-prices). Those have a box that is only yours. Choose a type at the top to see only its sources. **Several types** has those that know more than one, such as Wikidata, and UPCitemdb, which is asked when nobody else knows a barcode.

If you collect films, the TMDB key is the one worth getting. For comics, it's the Metron token.

## Comics

Metron is a database that comic readers keep together. It wants [a token](keys.md#metron).

Whoever runs the server can enter one for a household or a few friends. An account can make 20 requests a minute and 5,000 a day. Metron asks that apps used by many people don't share one account, so on a larger server everyone enters their own under **Your account → Data sources**. Your own is used for you, also when the server has one.

Without a token, HoardStuff asks the Grand Comics Database. It knows comics from all over the world and from every time, but gives other programs no lasting covers, and answers only 30 requests an hour. A search takes two to four of those. You can always [add your own picture](collections.md#add-pictures).

A collected edition with an ISBN is looked up at Open Library too.

What both databases say about comics is shared under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). If you publish it yourself, name them and share it the same way. The pictures belong to the comics' publishers.

## Music

Discogs is asked when MusicBrainz doesn't know a barcode, and when you choose **Search Discogs too** below the results of a search. That needs [a key](keys.md#discogs), which also lets everyone on the server [link their Discogs account](linking.md#discogs) by saying yes there. If you linked your account with a token of your own, that is used for what you look up too.

Discogs doesn't let other programs keep its pictures. If MusicBrainz knows the same release, the cover comes from there. Otherwise [add your own](collections.md#add-pictures).

## LEGO sets

Type the number on the box, or part of the name. A scanned barcode also works when a shop's name for it has the number in it. Rebrickable's list is fetched once a day and searched on your server, so nobody sees what you look for.

## Cards

A search looks in all three games at once. To narrow it, open **Search by name, game, set or number**: a set and a number are the quickest way to the very card you have. You can also type a card's number behind its name, such as **Charizard 4/102** or **LOB-005**.

The camera [recognizes cards by their picture](adding.md#a-card-without-a-barcode), so you don't have to type the name.

Magic and Yu-Gi-Oh! cards show up once, with a **Printings** button to pick the set yours is from. Foil or not is for you to say when a card was printed both ways.

Cards of other games, such as Lorcana or One Piece, are filled in by hand in the same collection.

## Sports cards, coins and stamps

There are databases for these, but we found none whose terms let an app keep the details and show them to the people you share with. If you know of one, [tell us](https://github.com/raetha/hoardstuff/issues).

For US and euro coins there are [coin books](collections.md#coin-books-and-stamp-books), which know the years and mints and fill in a coin's details when you add it from an empty place.

## Art and jewelry

These are filled in by hand, with [your own pictures](types.md#art-and-jewelry): most of it was only made once.

## Details stay up to date

Each thing's source is asked again every 30 days, and what is new is filled in. Whoever runs the server can change how often, or turn it off, under **Server settings → Data sources**. To do it now, open a thing and choose **Check for newer details**.

What you filled in or changed yourself is never overwritten. See [what you changed](collections.md#see-what-changed).

## What is sent

A lookup sends the source what you typed or scanned, and nothing about you. The one exception is the **contact address for lookups**, which is empty unless someone fills it in.

Your server asks the sources, not your browser, except for the small covers in search results, which your browser loads from the source. [Privacy](privacy.md#what-your-server-sends) has the whole list.

This product uses the TMDB API but is not endorsed or certified by TMDB.
