# Settings

## In the browser

Whoever runs the server finds these under **Settings**: the server's name, the currency symbol, whether anyone can make an account, whether people may make public links, how often details are checked again, and the [keys for lookups](lookups.md).

Accounts are under **People → Accounts on this server**.

## In the container

Set these in your Compose file, or in a `.env` file next to it.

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

The Compose files pass on only some of these. Add the others under `environment:`.

## Fix a browser setting in the container

Everything on the Settings page has a variable too. One that is set there can't be changed in the browser: `HOARDSTUFF_SITE_NAME`, `HOARDSTUFF_CURRENCY`, `HOARDSTUFF_OPEN_SIGNUP`, `HOARDSTUFF_PUBLIC_LINKS`, `HOARDSTUFF_TMDB_KEY`, `HOARDSTUFF_BGG_TOKEN`, `HOARDSTUFF_GOOGLE_BOOKS_KEY`, `HOARDSTUFF_REFRESH_DAYS`, `HOARDSTUFF_LOOKUP_CONTACT`.

## Keep secrets in files

Add `_FILE` to any `HOARDSTUFF_` name to read it from a file, such as a Docker secret: `HOARDSTUFF_TMDB_KEY_FILE=/run/secrets/tmdb`.
