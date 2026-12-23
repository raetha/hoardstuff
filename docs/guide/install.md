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

SQLite is built in, and a household needs nothing else. To use PostgreSQL or MariaDB, set `HOARDSTUFF_DATABASE_URL` before the first start. The [example Compose file](../../examples/docker-compose.yml.example) has both ready to switch on, and [Settings](settings.md) shows how the address is written.

There is no tool yet to move from one database to another.

## How the container is locked down

The image has no shell, and the Compose files make everything in it read-only except `/data`. It starts as root only to hand `/data` to `PUID` and `PGID`. To avoid even that, add `user: "1000:1000"`, remove `cap_add`, and give that user the data folder yourself.
