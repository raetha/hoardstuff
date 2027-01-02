# The HoardStuff guide

How to run HoardStuff and how to use it. To see it first, [look around the demo](https://raetha.github.io/hoardstuff/demo/).

## Who HoardStuff is for

Small private groups of people who know each other: a family, some friends, a team, or a club such as a book club at work. Large or public servers aren't supported.

If you run a server, you are responsible for using each service's [key](keys.md) within that service's terms. For a small group that doesn't pay for it, these matter most:

| Service | What to know | Its own words |
| --- | --- | --- |
| TMDB | Free as long as making money isn't the purpose | [Questions and answers](https://developer.themoviedb.org/docs/faq), [terms](https://www.themoviedb.org/api-terms-of-use) |
| BoardGameGeek | Only for non-commercial use. For a business, or to raise money, it wants another agreement | [Using the XML API](https://boardgamegeek.com/using_the_xml_api), [terms](https://rpggeek.com/wiki/page/XML_API_Terms_of_Use) |
| IGDB | Keep the client secret to yourself, and don't pass it on | [Twitch's agreement](https://legal.twitch.com/legal/developer-agreement) |
| Google Books | Don't ask people money for using it | [Terms](https://developers.google.com/books/terms.html) |
| Discogs | Its pictures, prices and people's collections aren't for commercial use or for passing on | [Terms](https://support.discogs.com/hc/en-us/articles/360009334593) |
| Brickset | 100 searches a day for everyone together. It wants to hear from you if you need more | [Web services](https://www.brickset.com/article/52666/brickset-web-services) |
| Metron | It asks that everyone has an account of their own, also on a self-hosted server, so the server can't have a token for everyone | [How many accounts](https://metron-project.github.io/blog/commercial-api-use) |
| PriceCharting, BrickEconomy, Numista | Each key is for one person, so the server can't have one | [PriceCharting](https://www.pricecharting.com/api-documentation), [BrickEconomy](https://brickeconomy.com/legal-terms-of-service), [Numista](https://en.numista.com/api/license.php) |

This describes what HoardStuff is made for. What you may do with it is in its [license](../../LICENSE.md), which this doesn't change.

## Using it

- [Collections](collections.md): start one, find things in it, and move them
- [Finding things and statistics](finding.md): narrow a search, and see your collections in numbers
- [What things are worth](values.md): current values, market prices and a report for your insurer
- [Favorites and lists](lists.md): group things across your collections, and share just those
- [Wish lists](wishes.md): what you would like, links to shops, and gifts without doubles
- [Adding things](adding.md): scan, search or type
- [Decks](decks.md): which of your cards you play with together, and moving them in and out
- [On your phone](phone.md): scan in a shop, install it, and look things up without a connection
- [Places](places.md): keep track of where things are
- [Tags on your things](tags.md): QR labels, stickers and NFC tags, and scanning things into a box
- [Lending](lending.md): see who has your things, and ask to borrow theirs
- [Bringing in a list](importing.md): from Goodreads, DVD Profiler, BoardGameGeek, CLZ Comics, ebooks or a spreadsheet
- [Linking accounts](linking.md): keep your books, films, comics, records and LEGO sets in step with Hardcover, Trakt, Simkl, Metron, Discogs, Rebrickable and Brickset
- [Choosing a service](comparing.md): Trakt or Simkl, Rebrickable or Brickset, and others side by side
- [Types and fields](types.md): what each type keeps, add your own details, and make your own types
- [Removing things](removing.md): the bin, and what you sold, gave away or lost
- [Sharing](sharing.md): families, friends, single people and public links
- [Export](export.md): take your collections with you, in Excel, CSV, JSON, YAML or as a Goodreads list, and bring them back
- [Your own programs](api.md): let a dashboard, a script or an app read and change your collections, with the API
- [Signing in](signing-in.md): authenticator apps, passkeys, recovery codes and deleting your account
- [Themes and screen readers](themes.md): colours, light and dark, high contrast, and using HoardStuff with a keyboard or a screen reader

## Your data

- [Privacy](privacy.md): what HoardStuff keeps, what it sends to others, and how to delete it

## Running it

- [Install](install.md): start the container, and open it to the rest of the house
- [Settings](settings.md): what to set in the browser, and what in the container
- [The marketplace](marketplace.md): choose the types, features, services and themes on your server, and keep them current
- [Sign in with Authentik and others](single-sign-on.md): use the accounts people have at your own sign-in service, or at Google
- [HTTPS and proxies](https.md): certificates, and running behind a reverse proxy
- [Safely on the internet](internet.md): let others in without opening up your home
- [Encryption](encryption.md): what is encrypted and how, also against quantum computers
- [Where details come from](lookups.md): the sources, and the keys that get you more
- [Getting keys](keys.md): step by step, for each source that wants one
- [Updates and backups](upkeep.md): keep it current, and keep it safe
