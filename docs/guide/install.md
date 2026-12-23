# Install

You need a machine that runs [Docker](https://docs.docker.com/engine/install/) with Compose, such as a home server, a NAS or a Raspberry Pi with a 64-bit system.

> There is no release yet, so for now HoardStuff is built from its source. That takes a few minutes the first time.

## Start it

```sh
git clone -b dev https://github.com/raetha/hoardstuff
cd hoardstuff
docker compose up -d --build
```

Open `http://localhost:8000`, or the server's address with `:8000`, and make the first account. That account runs the server, so the page asks for a setup code that only you can read. It is in the container's log once you have opened the page:

```sh
docker compose logs hoardstuff
```

Then put up [your first collection](collections.md), and add the rest of the household under **People → Accounts on this server**.

## Try it with sample collections

To look around first, run this before making an account, then sign in as `alex` or `robin` with the password `look-around`:

```sh
docker compose exec hoardstuff python3 entrypoint.py demo
```

Everyone can read that password here, so don't put this on the internet. To start over, stop the container and empty its data folder.

## Open it with a name and https

[Passkeys](signing-in.md) and scanning with a phone's camera need https, and so does any use from outside your home. HoardStuff can do it itself, or a reverse proxy in front does: see [HTTPS and proxies](https.md). For use from outside, start with [Safely on the internet](internet.md).

## Use another database

SQLite is built in, and it is the best choice for a household: the quickest of the three for one server, with nothing to look after and one folder to back up. We tried it with 10,000 things in one household, and with 310,000 on one server.

Choose **PostgreSQL** when many people use the server at the same time, or when you want it to grow into a public one. **MariaDB** works just as well at home, if you already run it. There is a ready setup for each, with Valkey beside it so that HoardStuff can use several processor cores:

| Setup | Holds |
| --- | --- |
| [postgres/compose.yaml](../../examples/databases/postgres/compose.yaml) | HoardStuff, PostgreSQL 18, Valkey 9 |
| [mariadb/compose.yaml](../../examples/databases/mariadb/compose.yaml) | HoardStuff, MariaDB 11.8, Valkey 9 |

1. Copy one of them to a folder of its own, with [.env.example](../../examples/databases/.env.example) beside it as `.env`.
2. Set the two passwords in `.env`.
3. Run `docker compose up -d`.

The database and Valkey are on a network of their own that nothing outside can reach, and have no open ports. Keep it that way: whoever can write to Valkey can take over HoardStuff.

For a database you already have, set `HOARDSTUFF_DATABASE_URL` before the first start. [Settings](settings.md) shows how the address is written.

You can start with SQLite and [move to another database later](upkeep.md#move-to-another-database), with everything in it.

HoardStuff doesn't use any PostgreSQL extensions, so the plain image is all you need.

## How the container is locked down

The image has no shell, and the Compose files make everything in it read-only except `/data`. It starts as root only to hand `/data` to `PUID` and `PGID`. To avoid even that, add `user: "1000:1000"`, remove `cap_add`, and give that user the data folder yourself.
