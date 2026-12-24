# Install

You need a machine that runs [Docker](https://docs.docker.com/engine/install/) with Compose, such as a home server, a NAS or a Raspberry Pi with a 64-bit system.

## Start it

```sh
mkdir hoardstuff && cd hoardstuff
curl -fsSo compose.yaml https://raetha.github.io/hoardstuff/compose.yaml
docker compose up -d
```

This saves the [Compose file](../../examples/docker-compose.yml.example) in a new folder and starts HoardStuff from its published image, `ghcr.io/raetha/hoardstuff`. Your data goes in the `data` folder beside it. To change the port or another setting, save [.env.example](../../examples/.env.example) there as `.env`, edit it and run `docker compose up -d` again.

Open `http://localhost:8000`, or the server's address with `:8000`, and follow the steps. The first one asks for a setup code that only you can read, so that nobody else can take your new server. It is in the container's log once you have opened the page:

```sh
docker compose logs hoardstuff
```

1. **The database.** The built-in one is the best choice for most homes. For [another one](#use-another-database), HoardStuff can make its own database there, or shows you how to.
2. **This server.** Its name, language, time zone, 12 or 24 hour clock and currency. You can change these later under **Server settings**, and people can pick another language, time zone and clock for themselves under **Your account**.
3. **Your account.** It runs the server.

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

### A database server you already have

Start HoardStuff without a database in its Compose file, and choose PostgreSQL or MariaDB in the first setup step. HoardStuff has to be able to reach it: put both containers on the same Docker network and give the other container's name, or give the machine's address. `localhost` doesn't work, since in a container that is the container itself.

- **Let HoardStuff make it:** give the name and password of an administrator, such as `postgres` or `root`. HoardStuff uses them once, to make a database and a user that can only use that database, and doesn't keep them.
- **Make it yourself:** the page shows what to run on the database server, with a password made up for you. Then fill in where the server is.

If the database already has HoardStuff accounts in it, say because you lost the data folder, HoardStuff asks first and then uses it as it is.

Your choice is kept in `database_url` in the data folder, with the database's password, so keep that folder private. `HOARDSTUFF_DATABASE_URL` in the Compose file goes before it, and leaves that step out. [Settings](settings.md) shows how the address is written, also for a server that wants more options.

You can start with SQLite and [move to another database later](upkeep.md#move-to-another-database), with everything in it.

HoardStuff doesn't use any PostgreSQL extensions, so the plain image is all you need.

## How the container is locked down

The image has no shell, and the Compose files make everything in it read-only except `/data`. It starts as root only to hand `/data` to `PUID` and `PGID`. To avoid even that, add `user: "1000:1000"`, remove `cap_add`, and give that user the data folder yourself.
