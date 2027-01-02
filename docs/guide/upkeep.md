# Updates and backups

## Backups

HoardStuff makes a backup of itself every night at 3:00 and keeps the last seven. **Server settings → Backups** has them all. There you change when they are made and how many are kept, make one straight away, and download one.

A backup holds everything on the server: collections, history, pictures, receipts and other files, accounts, settings, the https certificate, and everything from the [marketplace](marketplace.md) with what is on or off and which version you use. Put back on an empty server, it gives you the same server again. It works while people use HoardStuff, and in the same way with SQLite, PostgreSQL and MariaDB. Only your Compose file, `.env`, [which database you chose](install.md#a-database-server-you-already-have) and what you [try out in the folder `/plugins`](https://github.com/raetha/hoardstuff-marketplace/blob/dev/docs/services.md#trying-it) aren't in it, so a backup also fits a server with another database. What HoardStuff downloaded, such as the model for keywords, is left out too, and downloaded again when it is needed. The two keys that your server makes for itself, `secret_key` and `backup_key`, stay out too, so that nobody can misuse them who gets hold of a backup. A new server makes its own.

- **Room:** pictures and files that didn't change are shared between the backups and the data folder, so each new backup takes about as much room as the database. HoardStuff leaves at least 200 MB of the disk free.
- **When something is wrong:** whoever runs the server sees a warning on their first page when a backup failed, or when the last one is more than a day late. A failed one is tried again after three hours.
- **Before an update** that changes the database, HoardStuff makes one more by itself when it starts. It can only do that with SQLite. With PostgreSQL or MariaDB, press **Back up now** before you update.
- **Who can get one:** a downloaded backup holds what people keep private, such as prices and notes, and what protects their accounts. So downloading asks for your password or passkey first, and the container's log says who did it.
- **Lock a download with a password** if you keep it with someone else or in the cloud. Then nobody else can read it, or change it without you noticing. **If you lose that password, the file is lost too:** HoardStuff doesn't keep it, and nobody can open the file without it. The file is in the [age](https://age-encryption.org) format, so you can also open it without HoardStuff: `age -d backup.zip.age > backup.zip`. The backups on the server itself aren't locked.

To make one from the command line, for your own scripts:

```sh
docker compose exec hoardstuff python3 entrypoint.py backup
```

### Keep backups on another disk

The backups are in `data/backups`, on the same disk as everything else. That helps after a mistake or a bad update, but not when the disk breaks. Give them another disk or a network folder in your Compose file:

```yaml
    volumes:
      - "./data:/data"
      - "/mnt/other-disk/hoardstuff:/backups"
    environment:
      HOARDSTUFF_BACKUPS_DIR: /backups
```

The first backup there copies every picture, and later ones only the new pictures. Some network folders can't share files between backups, and then each one takes the full size: keep fewer there.

You can also copy `data/backups` elsewhere with your own backup program. Each backup in it is a whole folder of plain files, so nothing has to be stopped. `rsync -aH` keeps the shared files shared.

### Put a backup back

This replaces everything on the server, for everyone, with what is in the backup.

1. Open **Server settings → Backups**. Choose **Put back…** beside a backup, or send one you downloaded. If it is locked, fill in its password.
2. HoardStuff checks it and gets it ready, while everyone can go on. Then you see what is in it.
3. Tick the box and choose **Put it back**. HoardStuff stops for a moment, makes a backup of what is there now, and starts again with the other. With SQLite and a small collection that takes a few seconds.
4. Sign in with the password you had when the backup was made. Everyone else has to sign in again too.

If you change your mind, put back the backup that was made just before. If anything goes wrong on the way, even a power cut, HoardStuff finishes it at the next start or leaves everything as it was, and the Backups page says which.

- **Only use a backup from someone you trust.** Whoever made it decides who can sign in to your server.
- **Was it changed?** HoardStuff seals each backup it makes, and the page says whether this one is still exactly as your server made it. One that was changed or damaged is refused. On another server, or after the data folder was lost, HoardStuff can't tell, unless the backup was locked: opening it with your password shows that nobody changed it since. So lock the ones you keep elsewhere. Backups from before HoardStuff had seals can't be told either.
- **Look at who runs the server** in the backup. The page names whoever does there and doesn't now.
- **Older versions:** a backup from one is brought up to date. For one from a newer version, update HoardStuff first.
- **Large files:** a proxy may stop them, such as Cloudflare at 100 MB. Copy the file to `data/backups` (or your own backup folder) instead, and it shows up on the page.
- **On a new server:** you don't need an account first. See [below](#put-a-backup-back-on-a-new-server).
- **Linked accounts** at other services may ask you to sign in there again.
- **Programs and apps** that use the [API](api.md) need a new token, or to sign in again.
- **What came from the marketplace** is checked again. If something can't be used here, the page names it before you say yes. That happens when it was changed, or when it is a test version and this server isn't a test build.

#### Plugins without a signature

Did you [add a plugin that the marketplace didn't sign](marketplace.md#add-a-package-from-a-file)? It is in the backup, but it is code that nobody checked, and somebody else could have put it there. So it only comes back when you say so:

1. The server has to allow such plugins: `HOARDSTUFF_UNSIGNED_PLUGINS: "true"` under `environment` in the Compose file. On a new server, set that first and run `docker compose up -d`.
2. Before you put the backup back, the page names each of them. Tick **Bring back these plugins too** only if you added them yourself.

Without the tick, the server starts without them, and all the rest comes back. A backup from before HoardStuff kept these plugins changes nothing about those that are on the server now.

### Put a backup back on a new server

For when the old server broke, or you move to another machine.

1. [Start HoardStuff](install.md#start-it) on the new one, open it and fill in the setup code from the log.
2. Choose the database. It can be another one than the backup came from.
3. On the next page, choose **Put a backup back** instead of filling it in. Send the file, or pick a backup that is in the backup folder already, such as on [another disk](#keep-backups-on-another-disk) that you connected again.
4. Look at what is in it, tick the box and choose **Put it back**. Then sign in with the password you had when the backup was made.

- **If the backup sends everyone to an https address,** the page names it. That address has to lead to the new server, or you can't open HoardStuff from another computer. Until it does, set `HOARDSTUFF_HTTPS_ONLY: "false"` under `environment` in the Compose file, and run `docker compose up -d`.
- **Passkeys** only work at the address they were made for. Use your password anywhere else.
- **If there were pictures or files in the data folder** without any account, say because only the database was lost, they stay in `data/before-restore-…`. Delete that folder if you don't miss anything.
- **If your proxy closes `/setup`,** as [our examples](internet.md) do, open HoardStuff at the machine's own address for this, or use the command below.

### Put one back without the browser

For when HoardStuff doesn't start any more.

1. Stop HoardStuff. Leave the database running, if it has its own container.

   ```sh
   docker compose stop hoardstuff
   ```

2. See which backups there are, and put one back:

   ```sh
   docker compose run --rm hoardstuff restore
   docker compose run --rm hoardstuff restore hoardstuff-2027-01-31-030000
   ```

3. Start it again with `docker compose up -d`, and sign in with the password you had then.

What was there before isn't lost. The old files are in `data/before-restore-…`, with the SQLite database if you use that. With PostgreSQL or MariaDB, a backup of the old database is made first. Delete the folder once all is well. If the old database is broken and can't be backed up, add `--discard-present` to the command.

If anything doesn't fit, the command says what, and changes nothing. You can also name a downloaded file that you put in the backup folder, such as `restore hoardstuff-2027-01-31-030000.zip`. If it is locked, the command asks for the password. It also names [plugins without a signature](#plugins-without-a-signature), which only come back when you add `--unsigned-plugins-too`.

A backup that was changed or damaged is refused here too. If it is all you have, and you know why it differs, such as from a failing disk, add `--even-if-changed`. Its database still has to be whole.

## Move to another database

Everything can move from SQLite to PostgreSQL or MariaDB, and back: accounts, collections, history and settings. Pictures, receipts and other files stay in the `data` folder. It took 6 seconds with 10,000 things and a minute and a half with 310,000.

It isn't needed for speed at home. SQLite was the quickest in our tests, also with 10,000 things in one household. Move when many people use the server at once.

1. Update HoardStuff and start it once, so that the old database is up to date. Then stop it with `docker compose down`, and keep a copy of the `data` folder.
2. Get the [setup for the new database](install.md#use-another-database) ready in a folder of its own, but don't start it. Move your `data` folder there, next to `compose.yaml`, and copy over what you changed in your old `.env`.
3. Copy everything. This starts the new database by itself:

   ```sh
   docker compose run --rm hoardstuff copy_database
   ```

4. Run `docker compose up -d`, sign in and look around. Everyone's password, passkeys and links still work.

The old database, `data/hoardstuff.db`, isn't changed. Delete it once you're happy with the new one.

If anything doesn't fit, the command says what, and copies nothing. It also refuses a new database that already has accounts in it. If you started HoardStuff and made an account there first, stop it, empty the `db` folder and try again.

To go back to SQLite, or to move from any other database, give the command the old one's address. The new database is always the one HoardStuff is set up with, and without an address that is SQLite. An old `hoardstuff.db` has to be out of the way first, and so does `database_url` if you [chose the database when you set HoardStuff up](install.md#a-database-server-you-already-have):

```sh
docker compose stop hoardstuff
mv data/hoardstuff.db data/before.db
docker compose run --rm -e HOARDSTUFF_DATABASE_URL= hoardstuff copy_database postgres://hoardstuff:password@db/hoardstuff
```

Then use the [Compose file without a database](../../examples/docker-compose.yml.example) again.

## A new major version of PostgreSQL

PostgreSQL 19 can't read the files of version 18. Make a [backup](#backups), stop everything, change the version, empty the `db` folder, and [put the backup back](#put-a-backup-back).

## Update

With PostgreSQL or MariaDB, make a [backup](#backups) first, since an update can change the database. With SQLite, HoardStuff does that by itself. Then, in the folder with your Compose file:

```sh
docker compose pull && docker compose up -d
```

When it starts, HoardStuff updates the database by itself, whichever version it was from. You don't have to start over, also not between [test builds](#test-builds).

New types of collection that come with an update are offered when someone starts a collection. If you don't want one on your server, [turn it off](types.md#pick-the-types-of-your-server).

## Check the database

HoardStuff compares its database with what it expects each time it starts, and repairs what it can. **Server settings → Database** does the same while it runs, and says what is different.

A repair only adds what is missing. It never deletes anything or changes what you entered. What it can't repair that way is listed there and in the container's log, and left as it is:

- **A column that this version doesn't know** usually comes from a newer or an unfinished build. It does no harm, unless the page says that nothing can be added without it.
- **Anything else:** [put back a backup](#put-a-backup-back) from before it went wrong, or [report it](https://github.com/raetha/hoardstuff/issues) with what the page says.

If HoardStuff can't start because the database can't be updated, the log says why.

If it says that an older test build used the database last, nothing was changed. Set `IMAGE_TAG` to the last test build of the version it names, such as `0.1.0-dev.120`, and start HoardStuff once. The [list of images](https://github.com/raetha/hoardstuff/pkgs/container/hoardstuff) has them. Then go back to the tag you had. This never happens between releases.

A database from a test build before 23 December 2026, 03:00 UTC, can't be updated: move the `data` folder aside and start with a new one.

## Security updates

Once there are releases, `latest` and `X.Y` (such as `0.1`) always point to a tested image with recent fixes: each month the latest release is rebuilt with current system packages. [Update](#update) once a month to get them.

`X.Y.Z` stays exactly as released, and each rebuild also has a tag that never moves, such as `0.1.0.1`.

## Test builds

Each change on the `dev` branch that affects the app publishes `ghcr.io/raetha/hoardstuff:dev`. Until the first release, the Compose files run that. Each build also has a tag that never moves, such as `0.1.0-dev.65`.

`IMAGE_TAG` in `.env` picks another tag than the Compose file's own. Once there are releases, `IMAGE_TAG=latest` moves you to them, and `IMAGE_TAG=dev` is for trying what comes next. To go back from a test build to a release that is older, also [put back a backup](#put-a-backup-back) from before if the test build had changed the database.

## When something goes wrong

HoardStuff writes what goes wrong to the container's log. To save it to a file, to look through or to add to a [bug report](https://github.com/raetha/hoardstuff/issues):

```sh
docker compose logs --timestamps hoardstuff > hoardstuff.log
```

Accounts being linked, each sync with how many things it found, and every error from another service are in there. Docker keeps the log when the container restarts, but not when it is made anew, such as with an update. So save it before you update. HoardStuff itself keeps no other log.

The log has usernames and the IP addresses people signed in from, so take those out before you post it anywhere.
