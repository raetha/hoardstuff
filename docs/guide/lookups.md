# Where details come from

| Collection | Without a key | With a key |
| --- | --- | --- |
| Books | Open Library, then Google Books | More Google Books requests |
| Music | MusicBrainz and the Cover Art Archive | |
| DVDs and Blu-rays | Wikidata: facts, no posters | [TMDB](https://www.themoviedb.org/settings/api): posters and more; free for personal use |
| Board games | Wikidata: facts, no box art | [BoardGameGeek](https://boardgamegeek.com/applications): box art, complexity, mechanics; it approves each application |
| Any barcode | UPCitemdb, 100 lookups a day | |

Film and game databases don't know barcodes, so those are looked up as a product first, and you pick the right one from the titles found.

## Add a key

Whoever runs the server pastes keys under **Settings → Looking things up**. They are used for everyone on the server.

You can also use a key of your own, for just what you look up, or give one to your whole family if you manage it: open **Your account → Your lookup keys**. Your own key is used first, then your family's, then the server's.

If you collect films, the TMDB key is the one worth getting.

## Details stay up to date

Each thing's source is asked again every 30 days, and what is new is filled in. Whoever runs the server can change how often, or turn it off, under **Settings → Looking things up**. To do it now, open a thing and choose **Check for newer details**.

What you filled in or changed yourself is never overwritten. See [what you changed](collections.md#see-what-changed).

## What is sent

A lookup sends the source what you typed or scanned, and nothing about you. The one exception is the **contact address for lookups**, which is empty unless someone fills it in.

Your server asks the sources, not your browser, except for the small covers in search results, which your browser loads from the source.

This product uses the TMDB API but is not endorsed or certified by TMDB.
