# Updates and backups

## Back it up

Everything is in the `data` folder next to your Compose file: the SQLite database, the covers and the secret key. Stop the container before copying it, so that the copy is whole:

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

## Test builds

Each change on the `dev` branch that affects the app publishes `ghcr.io/raetha/hoardstuff:dev`. To run it instead of building, start from the [example Compose file](../../examples/docker-compose.yml.example) and set `IMAGE_TAG=dev`.

Once there are releases, you go back to one by setting the tag to `latest` again, and restoring a backup from before if the test build had changed the database.
