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

Do you have a backup of another HoardStuff? After the first step you can [put it back](upkeep.md#put-a-backup-back-on-a-new-server) instead of going on.

1. **The database.** The built-in one is the best choice for most homes. For [another one](#use-another-database), HoardStuff can make its own database there, or shows you how to.
2. **This server.** Its name, language, time zone, 12 or 24 hour clock and currency. You can change these later under **Server settings**, and people can pick another language, time zone and clock for themselves under **Your account**.
3. **What you collect.** A new server has nothing turned on, so tick what you want: types such as books, and features such as loans or lists. Tick nothing, and you start with only the [types you make yourself](types.md#your-own-types).
4. **What goes with that.** The services that fill in details for those types, and features such as decks for card games. They are ticked because they go with what you chose, and you can untick any. The [marketplace](marketplace.md) has everything later too.
5. **Your account.** It runs the server.

HoardStuff is made for [small private groups](README.md#who-hoardstuff-is-for), and large or public servers aren't supported.

Then put up [your first collection](collections.md), and add the rest of the household under **People → Accounts on this server**.

## Try it with sample collections

To look around first, run this before making an account, then sign in as `alex` or `robin` with the password `look-around`:

```sh
docker compose exec hoardstuff python3 entrypoint.py demo
docker compose restart hoardstuff
```

This turns on everything that the samples show, which is why HoardStuff has to start again. Everyone can read that password here, so don't put this on the internet. To start over, stop the container and empty its data folder.

## Open it with a name and https

[Passkeys](signing-in.md) and scanning with a phone's camera need https, and so does any use from outside your home. HoardStuff can do it itself, or a reverse proxy in front does: see [HTTPS and proxies](https.md). For use from outside, start with [Safely on the internet](internet.md).

## Use another database

SQLite is built in, and it is the best choice for a household: the quickest of the three for one server, with nothing to look after and one folder to back up. We tried it with 10,000 things in one household, and with 310,000 on one server.

Choose **PostgreSQL** when many people use the server at the same time, or when you want it to grow into a public one. **MariaDB** works just as well at home, if you already run it. There is a ready setup for each, with [Valkey beside it](#workers-and-valkey) so that HoardStuff can use several processor cores:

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

## Workers and Valkey

**One worker without Valkey is right for most homes,** and for any low-powered machine. That is what you get when you set nothing. This is about how HoardStuff runs, and is the same for every database.

### What another worker does

A worker is a copy of HoardStuff that answers people. One worker already answers several people at a time, but it can only calculate on about one processor core. A second worker can use a second core.

- **It doesn't make a page faster.** Someone who is alone on the server notices no difference.
- **It helps when several people open heavy pages at the same moment,** such as searches and statistics over thousands of things, on a machine with cores to spare.
- **It costs memory all the time,** and hardly any processor time while nobody is using it.

We measured this with the sample collections for memory, and with 10,000 things for speed:

| | One worker | Two workers |
| --- | --- | --- |
| Memory after a start | 86 MB | 140 MB |
| Memory after some use | 110 to 120 MB | 190 to 205 MB |
| One search, nobody else busy | 0.1 seconds | 0.1 seconds |
| Four people, three searches each at once, on several cores | 1.8 seconds | 1.4 seconds |
| The same on one core | 1.4 seconds | 2.3 seconds |

The first search after a change takes 0.3 seconds. Large collections take more memory: 170 to 185 MB with 10,000 things and two people searching them. A slower processor takes longer, a Raspberry Pi 4 perhaps four or five times as long. Set the number with `HOARDSTUFF_WORKERS`, or with `WORKERS` in the `.env` of the setups that have Valkey, and never to more than the machine has cores.

### What Valkey does

Valkey, or Redis, which works the same, is a small memory that all workers share. Without it each worker keeps its own, and HoardStuff can't see what the other one knows. It holds:

- **How often a password was guessed wrong.** Without Valkey each worker counts for itself, so with two workers someone gets up to twice as many guesses before they have to wait.
- **When a lookup service was last asked.** Services such as MusicBrainz allow one question a second. Two workers that don't know of each other can ask too fast, and may be refused.
- **Answers from lookups,** for a day, so that the same question isn't asked twice.
- **Who is signed in,** as a copy. The database keeps that too, so nobody has to sign in again when Valkey starts afresh.

**With more than one worker, use Valkey.** With one worker, it does little: HoardStuff keeps all this in its own memory, and Valkey only saves the wrong guesses and lookup answers from being forgotten when HoardStuff restarts. It doesn't make pages, searches or statistics faster, with SQLite or any other database.

It took about 11 MB of memory in our test. Once HoardStuff is set to use it, it has to be running: while it is stopped, pages show an error. Your collections are never kept in it.

Its log may start with **"WARNING Memory overcommit must be enabled!"** You can leave that. It is about saving to disk, which these setups turn off. The setting belongs to the machine and not to the container: `sudo sysctl vm.overcommit_memory=1` there stops the warning until the next restart, and the line `vm.overcommit_memory = 1` in a file in `/etc/sysctl.d/` stops it for good.

### Set it up with SQLite

[sqlite/compose.yaml](../../examples/databases/sqlite/compose.yaml) holds HoardStuff with its built-in database, two workers, and Valkey 9.

1. Copy it to the folder that has your `data` folder, in place of the Compose file there, or to a new folder. Put [.env.example](../../examples/databases/.env.example) beside it as `.env`, and take over what you had set in the old one.
2. Set `VALKEY_PASSWORD` in `.env`. SQLite has no password, so leave the other one empty.
3. Run `docker compose up -d`.

To go back to one worker, remove `HOARDSTUFF_REDIS_URL` and `HOARDSTUFF_WORKERS` from the Compose file, and the `valkey` service with the `depends_on` that names it. Nothing is lost.

## How the container is locked down

The image has no shell, and the Compose files make everything in it read-only except `/data`. It starts as root only to hand `/data` to `PUID` and `PGID`. To avoid even that, add `user: "1000:1000"`, remove `cap_add`, and give that user the data folder yourself.
