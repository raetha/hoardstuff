# Changelog

What changes for people who run HoardStuff. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

HoardStuff keeps track of what your household collects, on your own server. Start the container, open it in a browser, make your account and put up your first shelf.

### Added

- **Shelves:** every collection is a painted shelf of spines, sized and coloured by what is on it. Covers, and a table with the details that matter for each type, are one click away.
- **Themes:** pick HoardStuff, Library, Harbour or High contrast under your account. Each has a light and a dark version, and changes with your device unless you choose one.
- **For every eye and hand:** everything works with the keyboard, words stand out enough to read in every theme, and screen readers get names for what is only a picture. Stronger contrast set on your device is followed.
- **Set up in the browser:** a new server takes you through its database, name, language, time zone, clock and currency before you make your account. Keep the built-in database, or let HoardStuff make its own on your PostgreSQL or MariaDB server. If you would rather do that yourself, it shows you what to run.
- **Your time:** pick a time zone and a 12 or 24 hour clock for the server, and each person can pick their own.
- **Languages:** whoever runs the server picks the language it starts in, and each person can pick another one for themselves. English is the only one so far; others appear in the list as they are translated.
- **Your own look:** whoever runs the server can give it its own colours and logo, for light and for dark pages.
- **Collections for** books, DVDs and Blu-rays, music (CD, LP, cassette, digital), comics, board games, video games, LEGO sets, collectible card games, sports cards, coins and stamps, plus types you make yourself, filled in by hand with the fields you choose, and with the columns you choose in the table. You can add your own fields to the built-in types too.
- **Only what you collect:** turn types on or off for yourself, or on for your whole family. What you don't collect stays off your shelves, out of search and out of the lists you pick from, and nothing is deleted.
- **Updates that look after your data:** the database follows each new version by itself, test builds too. It is checked every time HoardStuff starts, and what is missing is repaired without touching what you entered. A page under Server settings shows it.
- **Lookups:** scan or type a barcode, ISBN or title, and the details and cover are filled in from Open Library, Google Books, MusicBrainz, TMDB, BoardGameGeek, IGDB, Metron, the Grand Comics Database, Rebrickable, Brickset, Scryfall, TCGdex, YGOPRODeck, Wikidata and UPCitemdb. Scanning a stack can add each sure match by itself.
- **Scan with your phone:** open the camera on the page where you add things and hold a barcode in front of it. Without https, where browsers don't allow that, take a photo of the barcode instead.
- **Do we have this?** The button beside the search box on every page scans a barcode and says whether it is on any shelf you can see, where it is and whose. If it isn't, add it from there.
- **On your home screen:** install HoardStuff on a phone, tablet or computer, and it opens like an app, with your server's name and logo.
- **Look things up without a connection:** keep a copy of your list on your phone if you want one, and search or scan it when your server can't be reached. It leaves out places, prices, notes and loans, and signing out deletes it.
- **Search by what you know:** a title, author, artist, director, actor, designer, publisher, label or year, with as many pages of results as there are. For a book, pick the edition you have. A barcode that nobody knows is kept when you then find the thing by name.
- **Bring in a list:** from Goodreads, StoryGraph, DVD Profiler, BoardGameGeek, Discogs, CLZ Comics, Kindle (with what you had in ComiXology), your EPUB and CBZ files or any spreadsheet. You see what is in it first, pick which lists to add, and nothing is added twice. Covers and missing details are looked up afterwards.
- **You and this book:** keep how far you are, when you read it, your rating and your review. Each person has their own, and nobody else sees it. Films, board games and video games have it too.
- **Link your Hardcover account** to a collection of books: how far you are in a book, when you read it and your ratings stay the same here and there. It never adds a book you don't own unless you ask for that.
- **Link your Trakt or Simkl account** to a collection of films: the films in it are marked as watched, with the date and your rating. Films you watched but don't have are never added. Your films go into your collection at Trakt if you want that, and nothing is changed at Simkl.
- **Link your Metron account** to a collection of comics: what you have, the days you read it and your ratings stay the same here and there.
- **See what syncs:** a collection that you sync shows the service's icon, with a mark when the service wants you to sign in again. One collection can sync with several services, and your other collections are left alone.
- **Privacy:** no trackers, and nothing is sent to HoardStuff's makers. A page in the guide lists what is kept and what goes to which service, and the footer links to it.
- **Plugins:** whoever runs the server can add services that HoardStuff doesn't have, by putting a file in a folder: to look things up, to read a list or to link an account.
- **What is missing from a series:** the Series view leaves a gap on the shelf for each book, film, game or comic you don't have yet, and says how many there are. Each series has a page that lists them, where you can add one, put it on a wish list or leave out what you aren't after. The lists come from TMDB, IGDB and Wikidata. For a series that none of them has, the numbers of your own things show the gaps.
- **Details that stay fresh:** each thing's source is asked again every 30 days, or as often as you say. What you filled in or changed yourself is never overwritten: you see it beside what the source says, and can go back to that.
- **History:** see what a thing's details used to be, who or what changed them, and put an earlier value back.
- **Your copy:** when and where you bought it, what you paid, its condition, and whether it's signed and by whom.
- **Receipts, rules and other files:** keep a PDF, photo or document with a thing, such as its receipt, manual or warranty. A file is private at first, like the price, and you choose which ones the others see. One receipt can go with several things. Whoever runs the server sets how much room each person has.
- **Where it is:** keep your own places, such as a house, a room, a shelf or a box, as deep as you like. Put one thing or a whole collection in a place, see what is in it, search and filter by it, and move a bookcase with everything on it. Only you or your family see places, never friends you share a collection with, or a public page.
- **Find anything by what it is:** search every collection at once and narrow it by author, genre, format, decade, series, shop, place, number of players or any field you added, and by ranges such as games of up to an hour. Each choice says how many things it leaves. An author, genre or publisher on a thing's page leads to the rest like it.
- **Statistics:** what you paid by month or year, where you buy the most, what you got each year, and your collections by author, genre, format, decade and more. Every bar opens the things it counts.
- **What it's worth now:** fill in the value of a thing beside what you paid. Magic, Pokémon and Yu-Gi-Oh! cards get the market price of their printing and finish. With your own key, video games get theirs from PriceCharting, LEGO sets from BrickEconomy and coins from Numista, checked again every week and turned into your currency. Statistics add it up and show what is worth the most.
- **Insurance report:** everything you have, room by room, with pictures, what you paid and what it's worth now, ready to print or save as a PDF.
- **Editions and series:** keep each edition of a book, film, album or game apart, and see a whole series together, such as all the Ghostbusters films.
- **Box sets:** a box takes one place on your shelf, and each film, album, book or game in it has its own page, rating and history. Search finds what is inside and says which box it is in.
- **Seasons of a series:** pick which ones a set has, or scan it and let the shop's title say. The series shows what you have over all your sets, and which seasons are missing.
- **The same thing twice:** count copies that are the same, and keep one that is signed, worn or somewhere else apart. When you scan something, you see whether you have it already, and whether someone who shares with you does. A thing's page lists every copy you can see and whose it is, and a search filter finds your doubles.
- **Ebooks and audiobooks** stand with your other books, with the file or app they are in, who reads them and how long they are. A book you own in several editions or formats shows them all in one place, whichever of your collections they are in.
- **Video games by platform:** pick the platform your copy is for, from the Atari 2600 to the Switch 2, note whether it's sealed, complete or only the game, and look at one platform at a time.
- **Comics, on paper and digital:** scan the barcode with the small one beside it to get the very issue and cover, or type a series and a number, such as Saga 12. Keep the cover or printing, the grade and who gave it, and for a digital comic the app or file it is in. Each run is a series of its own, in order.
- **LEGO sets** by the number on the box or by name, with theme, pieces and minifigures, and whether yours is sealed, complete or built.
- **Cards:** search Magic, Pokémon and Yu-Gi-Oh! at once, by name, set or number, and pick the printing you have. Keep the finish and the grade, and see a set in order. Other games, sports cards, coins and stamps have their own fields to fill in.
- **Large covers,** up to 2000 pixels, and your own pictures of anything, such as the page with the signature.
- **Your own lookup keys:** keys for TMDB, BoardGameGeek, IGDB, Metron and Google Books can belong to one person, a family or the whole server.
- **Accounts for everyone:** each person has their own collections, and shares any of them with one person or a whole group.
- **Families and friends:** make a group for each. A family's collections can belong to everyone in it, and its managers can change everything. Friends each look after their own things. People are asked before they are in a family.
- **Whose it is:** each thing in a shared collection has an owner, or is everyone's. People change what is theirs, managers change everything, and you can show only one person's things.
- **What you paid stays between you:** people you share with see what is in a collection. Only a thing's owner and the collection's managers also see its price, what it's worth, shop, date and notes, and any field you make private.
- **Favorites and lists:** mark what you love, and put things together under any name, across all your collections and types: the best of the year, or what to play on a rainy Sunday. Put everything a search finds in a list at once, and turn the tags of an imported file into lists.
- **Share a list by itself:** show it to a person, a group or anyone with a link, without opening the collections behind it. Prices, places, notes and owners stay hidden, and things that others only showed to you aren't passed on.
- **Lending:** note who has a thing, since when and when it should be back, whether or not they have an account. The Loans page shows everything that is out and who has it, what is late, and what you have from others.
- **Ask to borrow:** people you share with can ask for a thing on its page. Its owner sees that on their first page and says yes or no.
- **Wish lists:** as many as you like, with things of any type or none, kept apart from what you own. Find a thing by barcode or name, or paste a shop's page and get its name, picture and price where the shop gives them. Each wish links to its page at Amazon where that is known, and to searches at Amazon, eBay and the usual shops for its type, beside links of your own. When you get it, move it into a collection.
- **Gifts without doubles:** share a wish list with people, a group or anyone with a link. Others mark what they will give, and you never see that.
- **Its page at Amazon:** a thing links to its own product page there. Printed books find it by their ISBN, and many albums, films and games by what the lookup knows. For the rest there is a search, and you can paste the address of the right page.
- **Moving things:** the owner of a thing can move it between their own and shared collections.
- **Remove without regret:** what you remove, also a whole collection, waits in a bin for 30 days and comes back as it was.
- **Sold, given away or lost:** say what happened to a thing, when, who has it now and what you got for it. It leaves your shelves and counts, and stays on a page of its own that only you and those who manage the collection see.
- **Export:** take any of your collections with you as an Excel, CSV, JSON or YAML file, with every detail, your own fields and, if you like, the pictures. Take only your own things out of shared collections, get your books as a Goodreads list that other trackers read, or bring a JSON file into another HoardStuff.
- **Public links:** let anyone with the link look at a collection without an account. Places, prices, notes, barcodes, owners and your own fields stay hidden.
- **Safer sign-in:** add an authenticator app, passkeys or both to your account, and your password alone no longer lets anyone in. A passkey signs you in by itself, with your fingerprint, face, PIN or security key. Recovery codes cover a lost phone.
- **Sign in with Authentik,** Authelia, Keycloak, Pocket ID or another service of your own that speaks OpenID Connect, or with Google. People link their account themselves, or make one here if you allow that.
- **Forgot your password?** Get a new one through your email address, or sign in with that address. You also get an email when how you sign in is changed. Whoever runs the server fills in a mail server under Settings, and can then invite people and start a new password for them by email too.
- **Made for the open internet:** the first account needs a code from the container's log, guessing passwords is stopped even from many addresses, and strangers can't tie the server up with huge or half-sent requests.
- **HTTPS built in:** upload a certificate, or have HoardStuff get a free one from Let's Encrypt and renew it.
- **Works behind a reverse proxy:** name the proxies you trust, and HoardStuff knows the real address of everyone who comes through them. The log has every sign-in and wrong password with its address, and every request if you like.
- **Ready for the internet:** example setups for Traefik (its own or the one you have), nginx, Caddy and Cloudflare Tunnel, with a script that keeps them away from the rest of your home network, and a guide to opening HoardStuff to others safely.
- **Where you're signed in:** your account page lists every browser and device you're signed in with, when it was last used and from which address, and signs out any of them, or all the others at once.
- **Backups by themselves:** HoardStuff backs itself up every night, whichever database it uses, and keeps the last seven. Change when and how many in the browser, make or download one there, and put one back with a single command. You see a warning when a backup failed or is late, and there is one more before an update changes a SQLite database.
- **More for whoever runs the server:** make two-step sign-in a must for everyone, or for those who run the server, and delete someone's account without seeing what was in it.
- **Delete your account:** it takes everything that is yours along, also out of shared collections. In a family you can leave your things to someone instead, and what belongs to others always stays.
- **A dragon asleep on its books** is the logo, in the browser tab and on a phone's home screen.
- **One container,** with SQLite built in. PostgreSQL, MariaDB, and Redis or Valkey are supported, with a ready Compose setup for each database. Start with SQLite and move everything to another one later, or back, with one command. Settings, people and lookup keys are managed in the browser.
- **A locked-down image:** it holds Python and HoardStuff and no shell or installers, runs as an ordinary user without special rights, and with the example Compose file can write only to its data folder. Each month it is rebuilt with current security fixes, tested, and published again.
