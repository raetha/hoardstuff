# Updates and backups

## Back it up

Everything is in the `data` folder next to your Compose file: the SQLite database, the covers, the secret key, and the https certificate if HoardStuff has one. Stop the container before copying it, so that the copy is whole:

```sh
docker compose stop
cp -a data "data-$(date +%F)"
docker compose start
```

If you use PostgreSQL or MariaDB, back that up as well, with its own tools.

To restore, stop the container, put the copied folder back, and start it.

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
