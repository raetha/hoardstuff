# Updates and backups

## Back it up

Everything is in the `data` folder next to your Compose file: the SQLite database, the pictures, the receipts and other files people added, the secret key, and the https certificate if HoardStuff has one. Stop the container before copying it, so that the copy is whole:

```sh
docker compose stop
cp -a data "data-$(date +%F)"
docker compose start
```

Pictures, receipts and other files are in `data/media`. They never change once they are there, so a tool that only copies what is new, such as restic, Borg or `rsync`, keeps backups small.

To restore, stop the container, put the copied folder back, and start it.

### PostgreSQL or MariaDB

Back up the database as well as the `data` folder. Do the database first, so that every file it knows of is in the folder. With the [ready setups](install.md#use-another-database), while everything runs:

```sh
# PostgreSQL
docker compose exec -T db pg_dump -U hoardstuff -Fc hoardstuff > hoardstuff.dump
# MariaDB
docker compose exec -T db sh -c 'mariadb-dump --single-transaction -u hoardstuff -p"$MARIADB_PASSWORD" hoardstuff' > hoardstuff.sql
```

To restore, stop HoardStuff but not the database, read the file back in, and start it again:

```sh
docker compose stop hoardstuff
# PostgreSQL
docker compose exec -T db pg_restore -U hoardstuff -d hoardstuff --clean --if-exists < hoardstuff.dump
# MariaDB
docker compose exec -T db sh -c 'mariadb -u hoardstuff -p"$MARIADB_PASSWORD" hoardstuff' < hoardstuff.sql
docker compose start hoardstuff
```

A new major version of PostgreSQL, such as 19 after 18, can't read the old one's files. Make a backup, start the new version with an empty `db` folder, and restore into it.

## Move to another database

Everything can move from SQLite to PostgreSQL or MariaDB, and back: accounts, collections, history and settings. Pictures, receipts and other files stay in the `data` folder. It took 6 seconds with 10,000 things and a minute and a half with 310,000.

It isn't needed for speed at home. SQLite was the quickest in our tests, also with 10,000 things in one household. Move when many people use the server at once.

1. Update HoardStuff and start it once, so that the old database is up to date. Then stop it with `docker compose down`, and [back up](#back-it-up) the `data` folder.
2. Get the [setup for the new database](install.md#use-another-database) ready in a folder of its own, but don't start it. Move your `data` folder there, next to `compose.yaml`, and copy over what you changed in your old `.env`.
3. Copy everything. This starts the new database by itself:

   ```sh
   docker compose run --rm hoardstuff copy_database
   ```

4. Run `docker compose up -d`, sign in and look around. Everyone's password, passkeys and links still work.

The old database, `data/hoardstuff.db`, isn't changed. Delete it once you're happy with the new one.

If anything doesn't fit, the command says what, and copies nothing. It also refuses a new database that already has accounts in it. If you started HoardStuff and made an account there first, stop it, empty the `db` folder and try again.

To go back to SQLite, or to move from any other database, give the command the old one's address. The new database is always the one HoardStuff is set up with, and an empty `HOARDSTUFF_DATABASE_URL` means SQLite. An old `hoardstuff.db` has to be out of the way first:

```sh
docker compose stop hoardstuff
mv data/hoardstuff.db data/before.db
docker compose run --rm -e HOARDSTUFF_DATABASE_URL= hoardstuff copy_database postgres://hoardstuff:password@db/hoardstuff
```

Then use the [Compose file without a database](../../examples/docker-compose.yml.example) again.

## Update

Make a backup first, since an update can change the database. Until there is a release, updating means building the newest source:

```sh
git pull
docker compose up -d --build
```

## Security updates

Once there are releases, `latest` and `X.Y` (such as `0.1`) always point to a tested image with recent fixes: each month the latest release is rebuilt with current system packages. Update with:

```sh
docker compose pull && docker compose up -d
```

`X.Y.Z` stays exactly as released, and each rebuild also has a tag that never moves, such as `0.1.0.1`.

## Test builds

Each change on the `dev` branch that affects the app publishes `ghcr.io/raetha/hoardstuff:dev`. To run it instead of building, start from the [example Compose file](../../examples/docker-compose.yml.example) and set `IMAGE_TAG=dev`.

Once there are releases, you go back to one by setting the tag to `latest` again, and restoring a backup from before if the test build had changed the database.
