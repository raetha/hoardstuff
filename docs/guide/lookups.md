# Where details come from

| Collection | Without a key | With a key |
| --- | --- | --- |
| Books | Open Library, then Google Books | More Google Books requests |
| Music | MusicBrainz and the Cover Art Archive | [Discogs](https://www.discogs.com/settings/developers): pressings that MusicBrainz doesn't have; free, see [below](#music) |
| DVDs and Blu-rays | Wikidata: facts, no posters | [TMDB](https://www.themoviedb.org/settings/api): posters and more; free for personal use |
| Comics | Grand Comics Database: facts, no covers, 30 requests an hour | [Metron](https://metron.cloud/accounts/tokens/): covers, variants, characters and full barcodes; free, see [below](#comics) |
| Board games | Wikidata: facts, no box art | [BoardGameGeek](https://boardgamegeek.com/applications): box art, complexity, mechanics; it approves each application |
| Video games | Wikidata: facts, no box art | [IGDB](https://dev.twitch.tv/console/apps): box art, series, summary; free for personal use, see [below](#video-games) |
| LEGO sets | [Rebrickable](https://rebrickable.com): picture, theme, pieces, minifigures | [Brickset](https://brickset.com/tools/webservices/requestkey): barcode, age, larger pictures; free for 100 lookups a day |
| Card games | [Scryfall](https://scryfall.com) for Magic, [TCGdex](https://tcgdex.dev) for Pokémon, [YGOPRODeck](https://ygoprodeck.com) for Yu-Gi-Oh! | |
| Sports cards, coins, stamps | Nothing: you fill these in yourself | |
| Any barcode | UPCitemdb, 100 lookups a day | |

What things are worth comes from other places: see [market prices](values.md#market-prices).

Film and game databases don't know barcodes, so those are looked up as a product first, and you pick the right one from the titles found.

## Add a key

Whoever runs the server pastes keys under **Server settings → Looking things up**. They are used for everyone on the server.

You can also use a key of your own, for just what you look up, or give one to your whole family if you manage it: open **Your account → Your lookup keys**. Your own key is used first, then your family's, then the server's.

If you collect films, the TMDB key is the one worth getting. For comics, it's the Metron token.

## Comics

Metron is a database that comic readers keep together. To use it:

1. [Make an account](https://metron.cloud) there.
2. Make a token on [your tokens page](https://metron.cloud/accounts/tokens/), and paste it here.

Metron asks for an account for each person, and allows each 20 requests a minute and 5,000 a day. So if several of you collect comics, let everyone enter their own token under **Your lookup keys**.

Without a token, HoardStuff asks the Grand Comics Database. It knows comics from all over the world and from every time, but gives other programs no lasting covers, and answers only 30 requests an hour. A search takes two to four of those. You can always [add your own picture](collections.md#add-pictures).

A collected edition with an ISBN is looked up at Open Library too.

What both databases say about comics is shared under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). If you publish it yourself, name them and share it the same way. The pictures belong to the comics' publishers.

## Music

Discogs is asked when MusicBrainz doesn't know a barcode, and when you choose **Search Discogs too** below the results of a search. That needs a key, which also lets everyone on the server [link their Discogs account](linking.md#discogs) by saying yes there. If you linked your account with a token of your own, that is used for what you look up too.

1. Sign in at Discogs and open [the page for developers](https://www.discogs.com/settings/developers).
2. Choose **Create an application**. Any name will do, and the callback URL can stay empty.
3. Copy the **Consumer Key** and the **Consumer Secret**, and paste both here.

Discogs doesn't let other programs keep its pictures. If MusicBrainz knows the same release, the cover comes from there. Otherwise [add your own](collections.md#add-pictures).

## Video games

IGDB belongs to Twitch, so its key comes from there. It is two values, a client ID and a client secret:

1. Sign in to the [Twitch developer console](https://dev.twitch.tv/console/apps). Twitch wants two-factor authentication on your account first.
2. Choose **Register Your Application**. Any unused name will do. For the redirect URL enter `http://localhost`, which HoardStuff doesn't use.
3. Open the application with **Manage**, copy the **Client ID**, choose **New Secret** and copy that too.
4. Paste both here.

## LEGO sets

Type the number on the box, or part of the name. A scanned barcode also works when a shop's name for it has the number in it. Rebrickable's list is fetched once a day and searched on your server, so nobody sees what you look for.

## Cards

A search looks in all three games at once. To narrow it, open **Search by name, game, set or number**: a set and a number are the quickest way to the very card you have. You can also type a card's number behind its name, such as **Charizard 4/102** or **LOB-005**.

Magic and Yu-Gi-Oh! cards show up once, with a **Printings** button to pick the set yours is from. Foil or not is for you to say when a card was printed both ways.

Cards of other games, such as Lorcana or One Piece, are filled in by hand in the same collection.

## Sports cards, coins and stamps

There are databases for these, but we found none whose terms let an app keep the details and show them to the people you share with. If you know of one, [tell us](https://github.com/raetha/hoardstuff/issues).

## Details stay up to date

Each thing's source is asked again every 30 days, and what is new is filled in. Whoever runs the server can change how often, or turn it off, under **Server settings → Looking things up**. To do it now, open a thing and choose **Check for newer details**.

What you filled in or changed yourself is never overwritten. See [what you changed](collections.md#see-what-changed).

## What is sent

A lookup sends the source what you typed or scanned, and nothing about you. The one exception is the **contact address for lookups**, which is empty unless someone fills it in.

Your server asks the sources, not your browser, except for the small covers in search results, which your browser loads from the source. [Privacy](privacy.md#what-your-server-sends) has the whole list.

This product uses the TMDB API but is not endorsed or certified by TMDB.
