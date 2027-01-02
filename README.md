<h1><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/logo-dark.svg"><img src="docs/images/logo.svg" alt="HoardStuff" height="72"></picture></h1>

Self-hosted shelves for everything your household collects: books, DVDs, music, comics, board games, video games, LEGO sets, trading cards, coins, stamps, art, jewelry, furniture, and whatever else you hoard.

![The home page: each collection is a painted shelf of spines](docs/images/home.png)

**[Look around the demo](https://raetha.github.io/hoardstuff/demo/)**, with sample collections and nothing to install.

- **Scan it in.** Point your phone at a barcode, or type a title, author or publisher, and the details and the cover are filled in.
- **Take it to the shop.** Install it on your phone, scan a barcode and see whether you have it already, even without a connection.
- **Find it, and count it.** Narrow everything you own by author, genre, shop or any other detail, and see what you spend and collect in numbers.
- **Share it, or don't.** Everyone gets an account. Keep your own books, share the films, and decide who may look and who may edit.
- **Anything goes.** Make your own types of collection with your own fields, and add fields to the built-in ones.
- **Yours, ours or public.** Share with a family, friends or one person. Everyone looks after their own things, and a public link lets others look. Or share just a list, such as your favorites.
- **Lend it, and get it back.** One page shows what is out, who has it and what is late. People you share with can ask to borrow.
- **Nothing in the way.** You only see the types you collect, and all the others when you start a new collection.
- **One container.** SQLite is built in; PostgreSQL, MariaDB, and Redis or Valkey are there if you want them.

> HoardStuff is a prototype. There is no release yet, so for now you get the newest test build.

## Who HoardStuff is for

Small private groups of people who know each other: a family, some friends, a team, or a club such as a book club at work. Large or public servers aren't supported.

Whoever runs a server is responsible for using each service's key [within that service's terms](docs/guide/README.md#who-hoardstuff-is-for). This describes what HoardStuff is made for. What you may do with it is in its [license](LICENSE.md), which this doesn't change.

## Run it

With Docker, on a computer or server with an Intel, AMD or 64-bit ARM processor:

```sh
mkdir hoardstuff && cd hoardstuff
curl -fsSo compose.yaml https://raetha.github.io/hoardstuff/compose.yaml
docker compose up -d
```

Open <http://localhost:8000> and follow the steps. They ask for a setup code, which `docker compose logs hoardstuff` shows, and end with your account, which runs the server. Your data is in the `data` folder beside the Compose file. [Install](docs/guide/install.md) says more, also about other databases, and [Updates and backups](docs/guide/upkeep.md) how to stay up to date.

To look around with sample collections instead, run this before making an account, then sign in as `alex` or `robin` with the password `look-around`:

```sh
docker compose exec hoardstuff python3 entrypoint.py demo
docker compose restart hoardstuff
```

The sample accounts have a password everyone can read here, so don't put them on the internet. To start over, stop the container and empty its data folder.

## Guide

**[Read the guide](https://raetha.github.io/hoardstuff/guide/)**, or its pages here:

- Using it: [collections](docs/guide/collections.md), [finding things and statistics](docs/guide/finding.md), [adding things](docs/guide/adding.md), [places](docs/guide/places.md), [bringing in a list](docs/guide/importing.md), [linking accounts](docs/guide/linking.md), [types and fields](docs/guide/types.md), [favorites and lists](docs/guide/lists.md), [wish lists](docs/guide/wishes.md), [lending](docs/guide/lending.md), [sharing](docs/guide/sharing.md), [export](docs/guide/export.md), [removing things](docs/guide/removing.md), [what things are worth](docs/guide/values.md), [on your phone](docs/guide/phone.md), [signing in](docs/guide/signing-in.md), [Authentik and others](docs/guide/single-sign-on.md), [themes](docs/guide/themes.md)
- Running it: [install](docs/guide/install.md), [settings](docs/guide/settings.md), [https and proxies](docs/guide/https.md), [safely on the internet](docs/guide/internet.md), [where details come from](docs/guide/lookups.md), [getting keys](docs/guide/keys.md), [updates, backups and test builds](docs/guide/upkeep.md)

HoardStuff has no trackers and sends its makers nothing: see [privacy](docs/guide/privacy.md).

This product uses the TMDB API but is not endorsed or certified by TMDB. HoardStuff uses Trakt but is not endorsed or certified by Trakt.

## Help us make a phone app

HoardStuff already [works on your phone](docs/guide/phone.md), from the browser or your home screen. One day we'd like to make a real app too, one that also lets you add and change things without a connection.

Apple asks a yearly fee from everyone who puts an app in its store, so we need help from the community to get there. If you'd like to see that app, [sponsor HoardStuff on GitHub](https://github.com/sponsors/raetha). It's too early to say when it would come.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). HoardStuff's source is available under the [Functional Source License](LICENSE.md) (FSL-1.1-ALv2):

- Use it, change it and share it for free, at home or inside a company, and host it for others at no charge.
- Don't sell it, or a paid service that does the same job.
- Each version becomes available under Apache 2.0 two years after it comes out.

The licence itself is what counts, not this summary. Its typeface, Sofia Sans, is under the [SIL Open Font License](hoardstuff/static/fonts/OFL.txt). The icons of services come from [Simple Icons](https://simpleicons.org), except those of MusicBrainz, by the MetaBrainz Foundation under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/), and Hardcover, from [selfh.st/icons](https://github.com/selfhst/icons) under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) and made smaller. They stay the trademarks of those services.
