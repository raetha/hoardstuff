# Updates and backups

## Back it up

Everything is in the `data` folder next to your Compose file: the SQLite database, the covers, the secret key, and the https certificate if HoardStuff has one. Stop the container before copying it, so that the copy is whole:

```sh
docker compose stop
cp -a data "data-$(date +%F)"
docker compose start
```

To restore, stop the container, put the copied folder back, and start it.

### PostgreSQL or MariaDB

Back up the database as well as the `data` folder. With the [ready setups](install.md#use-another-database), while everything runs:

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
