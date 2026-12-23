<h1><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/logo-dark.svg"><img src="docs/images/logo.svg" alt="HoardStuff" height="72"></picture></h1>

Self-hosted shelves for everything your household collects: books, DVDs, music, board games, and whatever else you hoard.

![The home page: each collection is a painted shelf of spines](docs/images/home.png)

- **Scan it in.** A barcode, ISBN or title fills in the details and the cover.
- **Share it, or don't.** Everyone gets an account. Keep your own books, share the films, and decide who may look and who may edit.
- **Anything goes.** Make your own types of collection with your own fields, and add fields to the built-in ones.
- **Yours, ours or public.** Share with a family, friends or one person. Everyone looks after their own things, and a public link lets others look.
- **Nothing in the way.** Turn off what you or your family don't collect.
- **One container.** SQLite is built in; PostgreSQL, MariaDB, and Redis or Valkey are there if you want them.

> HoardStuff is a prototype. There is no release yet, so for now it runs from this source.

## Run it

With Docker, from the `dev` branch:

```sh
git clone -b dev https://github.com/raetha/hoardstuff
cd hoardstuff
docker compose up -d --build
```

Open <http://localhost:8000> and make the first account. That account runs the server. Do this straight away if others can reach the address, since whoever comes first gets it.

To look around with sample collections instead, run this before making an account, then sign in as `alex` or `robin` with the password `look-around`:

```sh
docker compose exec hoardstuff python3 entrypoint.py demo
```

The sample accounts have a password everyone can read here, so don't put them on the internet. To start over, stop the container and empty its data folder.

Once there are published images, copy [examples/docker-compose.yml.example](examples/docker-compose.yml.example) instead.

## Settings

Most things are set in the browser, under **Settings** and **People**. These are for the container:

| Variable | Default | What it does |
| --- | --- | --- |
| `HOARDSTUFF_URL` | | The address people open, such as `https://hoard.example.org`. Needed behind an HTTPS proxy, which must pass on `Host` and `X-Forwarded-Proto`. |
| `HOARDSTUFF_DATABASE_URL` | SQLite in `/data` | `postgres://user:password@host/name` or `mariadb://user:password@host/name`. Write special characters in the password as `%40` and so on. |
| `HOARDSTUFF_REDIS_URL` | | `redis://host:6379`, for Redis or Valkey. A household doesn't need it; it is for running several workers. |
| `HOARDSTUFF_ALLOWED_HOSTS` | `*` | Host names to answer to, separated by commas. |
| `HOARDSTUFF_WORKERS`, `HOARDSTUFF_THREADS` | `1`, `8` | How many requests run at once. More than one worker needs Redis or Valkey. |
| `HOARDSTUFF_SECRET_KEY` | made on first start | Signs sessions. Kept in `/data/secret_key`. |
| `HOARDSTUFF_LOG_LEVEL` | `INFO` | `DEBUG` to `ERROR`. |
| `PUID`, `PGID` | `1000` | Who owns the files in `/data` on the host. |
| `TZ` | `UTC` | Time zone for dates. |

Everything on the Settings page can be fixed here too, and then can't be changed in the browser: `HOARDSTUFF_SITE_NAME`, `HOARDSTUFF_CURRENCY`, `HOARDSTUFF_OPEN_SIGNUP`, `HOARDSTUFF_TMDB_KEY`, `HOARDSTUFF_BGG_TOKEN`, `HOARDSTUFF_GOOGLE_BOOKS_KEY`, `HOARDSTUFF_LOOKUP_CONTACT`. Add `_FILE` to any `HOARDSTUFF_` name to read it from a file, such as a Docker secret.

**Security updates:** `latest` and `X.Y` (such as `0.1`) always point to a tested image with recent fixes: each month the latest release is rebuilt with current system packages. Update with `docker compose pull && docker compose up -d`. `X.Y.Z` stays exactly as released, and each rebuild also has a tag that never moves, such as `0.1.0.1`.

**Locked down:** the image has no shell, and the Compose files make everything in it read-only except `/data`. It starts as root only to hand `/data` to `PUID` and `PGID`. To avoid even that, add `user: "1000:1000"`, remove `cap_add`, and give that user the data folder yourself.

**Passkeys** need HoardStuff open at a name with https, such as `https://hoard.example.org`, or at `localhost`. Browsers don't allow them over plain http or at a bare IP address, and each passkey only works at the name it was made for. Authenticator apps work everywhere, but the server's clock has to be right.

**Locked out?** Whoever runs the server can turn off two-step sign-in for someone under **People**. If that is you, run this, then sign in with your password:

```sh
docker compose exec hoardstuff python3 entrypoint.py two_step_off <username>
```

**Backups:** everything is in `/data`: the SQLite database, covers and the key. Stop the container before copying it. With another database, back that up as well.

## Where details come from

| Collection | Without a key | With a key |
| --- | --- | --- |
| Books | Open Library, then Google Books | More Google Books requests |
| Music | MusicBrainz and the Cover Art Archive | |
| DVDs and Blu-rays | Wikidata: facts, no posters | [TMDB](https://www.themoviedb.org/settings/api): posters and more; free for personal use |
| Board games | Wikidata: facts, no box art | [BoardGameGeek](https://boardgamegeek.com/applications): box art, complexity, mechanics; it approves each application |
| Any barcode | UPCitemdb, 100 lookups a day | |

Film and game databases don't know barcodes, so those are looked up as a product first, and you pick the right one from the titles found. A lookup sends the source what you typed or scanned, and nothing about you.

This product uses the TMDB API but is not endorsed or certified by TMDB.

## Test builds

Each change on the `dev` branch publishes `ghcr.io/raetha/hoardstuff:dev`. To go back to a release, set the image tag to `latest` again, and restore a backup from before if the test build had changed the database.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). HoardStuff's source is available under the [Functional Source License](LICENSE.md) (FSL-1.1-ALv2):

- Use it, change it and share it for free, at home or inside a company, and host it for others at no charge.
- Don't sell it, or a paid service that does the same job.
- Each version becomes available under Apache 2.0 two years after it comes out.

The licence itself is what counts, not this summary. Its typeface, Sofia Sans, is under the [SIL Open Font License](hoardstuff/static/fonts/OFL.txt).
