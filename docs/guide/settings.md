# Settings

## In the browser

Whoever runs the server finds these under **Server settings**, in the menu that opens from their initial at the top right of every page. **Your account** links there too. The page has the server's name, its [language](themes.md#language), the time zone, a 12 or 24 hour clock, the currency symbol and code, whether anyone can make an account, whether people may make public links, who has to use [two-step sign-in](signing-in.md), how much room each person has for receipts and other files, and which Amazon [wish lists](wishes.md) search (eBay follows its country). [Where details come from](lookups.md), the [keys](keys.md) for that, and how often details and [market prices](values.md) are checked again are behind its **Data sources** button. [Certificates and proxies](https.md) are behind its **HTTPS and proxies** button, [email](#email) behind **Email**, [Authentik, Google and others](single-sign-on.md) behind **Signing in**, [backups](upkeep.md#backups) behind **Backups**, and a [check of the database](upkeep.md#check-the-database) behind **Database**.

### Your own colours and logo

**Server settings → Colours and logo** makes HoardStuff look like yours.

- **Colours:** turn on **Give everyone the colours below**, and pick the top bar, the buttons and the background, once for light and once for dark pages. HoardStuff works out the colours of words and lines from them, so that they can always be read, and refuses a background that is too dark for the light version or too light for the dark one. People can't pick a [theme](themes.md) while this is on. They still choose between light and dark, and can switch to high contrast, which keeps your logo.
- **Logo:** upload one for light pages, one for dark pages, or both. PNG, WebP and JPEG work, up to 5 MB, and a square one with a see-through background looks best. It is also the icon in the browser's tab and on a phone's home screen. A logo by itself leaves people their themes.

With either of them, the bottom of each page says “Powered by HoardStuff”. The name at the top is **Name of this server**, under Server settings.

### Email

HoardStuff can send email through a mail server that you have an account with. People can then [get a new password by themselves](signing-in.md#forgot-your-password), and new ones are invited by email. Without it, everything else works.

1. Under **Server settings → HTTPS and proxies**, fill in the address people open. Links in emails start with it.
2. Under **Server settings → Email**, fill in the server, port and encryption that your provider's help pages give for sending mail with an app (SMTP), and an address to send from.
3. Save, and send yourself a test. If it fails, the page says why.

- **Gmail, iCloud, Fastmail and others** want an app password, which you make in your account there, instead of your usual one. Signing in at the provider (OAuth) isn't possible yet. Microsoft is moving Outlook.com and Microsoft 365 to that alone, so they may refuse a password.
- **A mail service** such as Amazon SES, Mailgun or Postmark suits a server with many people better, since personal accounts limit how much they send.
- **A mail server at home** can't be reached if you [closed off your home network](internet.md#keep-it-away-from-your-other-devices) with our script.

The password is kept in the database as it is, so use one that can only send mail. [Setting it in the container](#keep-secrets-in-files) keeps it out of there.

### People

Accounts are under **People → Accounts on this server**. There you add people, make a link for a new password, turn off someone's two-step sign-in when they lost their phone, let them help run the server, or block them.

**Delete** removes someone's account with everything that is theirs, just as when they [delete it themselves](signing-in.md#delete-your-account). You don't get to see what they had. If they share collections with their family, you choose whether their things in those stay with whoever manages the family.

## In the container

Set these in your Compose file, or in a `.env` file next to it.

| Variable | Default | What it does |
| --- | --- | --- |
| `HOARDSTUFF_CERT_FILE`, `HOARDSTUFF_KEY_FILE` | | A [certificate](https.md) that something else keeps up to date: where its two PEM files are in the container. Leave the second out if both are in one file. |
| `HOARDSTUFF_SSO_CA_FILE` | | The certificate of [an authority of your own](single-sign-on.md#a-certificate-authority-of-your-own), for signing in with your own service: where that PEM file is in the container. |
| `HOARDSTUFF_ACME_DIRECTORY` | Let's Encrypt | Another certificate service that speaks ACME, such as your own step-ca. |
| `HOARDSTUFF_BACKUPS_DIR` | `/data/backups` | Where [backups](upkeep.md#keep-backups-on-another-disk) go, such as a disk mounted in the container. |
| `HOARDSTUFF_DATABASE_URL` | what you chose at the first start | `postgres://user:password@host/name` or `mariadb://user:password@host/name`. Write special characters in the password as `%40` and so on. |
| `HOARDSTUFF_REDIS_URL` | | `redis://host:6379`, for Redis or Valkey. A household doesn't need it; it is for running several workers. |
| `HOARDSTUFF_ALLOWED_HOSTS` | `*` | Host names to answer to, separated by commas. |
| `HOARDSTUFF_WORKERS`, `HOARDSTUFF_THREADS` | `1`, `16` | How many requests run at once. More than one worker needs Redis or Valkey. |
| `HOARDSTUFF_SECRET_KEY` | made on first start | Signs sessions. Kept in `/data/secret_key`. |
| `HOARDSTUFF_LOG_LEVEL` | `INFO` | `DEBUG` to `ERROR`. |
| `PUID`, `PGID` | `1000` | Who owns the files in `/data` on the host. |
| `TZ` | `UTC` | Time zone of the log, and of everything else until you pick one in the browser. |

The Compose files pass on only some of these. Add the others under `environment:`.

## Fix a browser setting in the container

Everything on the Server settings pages has a variable too. The logo is the exception. One that is set there can't be changed in the browser, and colours look like `#1f1428`: `HOARDSTUFF_SITE_NAME`, `HOARDSTUFF_LANGUAGE` (`en`), `HOARDSTUFF_TIME_ZONE` (such as `Europe/Amsterdam`), `HOARDSTUFF_HOURS` (`12` or `24`), `HOARDSTUFF_CURRENCY`, `HOARDSTUFF_CURRENCY_CODE`, `HOARDSTUFF_SITE_COLORS`, `HOARDSTUFF_LIGHT_BAR`, `HOARDSTUFF_LIGHT_BUTTONS`, `HOARDSTUFF_LIGHT_BACKGROUND`, `HOARDSTUFF_DARK_BAR`, `HOARDSTUFF_DARK_BUTTONS`, `HOARDSTUFF_DARK_BACKGROUND`, `HOARDSTUFF_OPEN_SIGNUP`, `HOARDSTUFF_PUBLIC_LINKS`, `HOARDSTUFF_TMDB_KEY`, `HOARDSTUFF_BGG_TOKEN`, `HOARDSTUFF_METRON_TOKEN`, `HOARDSTUFF_IGDB_CLIENT_ID`, `HOARDSTUFF_IGDB_CLIENT_SECRET`, `HOARDSTUFF_BRICKSET_KEY`, `HOARDSTUFF_GOOGLE_BOOKS_KEY`, `HOARDSTUFF_REFRESH_DAYS`, `HOARDSTUFF_PRICE_DAYS`, `HOARDSTUFF_AMAZON_SITE`, `HOARDSTUFF_LOOKUP_CONTACT`, `HOARDSTUFF_URL`, `HOARDSTUFF_LETS_ENCRYPT`, `HOARDSTUFF_HTTPS_ONLY`, `HOARDSTUFF_TRUSTED_PROXIES`, `HOARDSTUFF_LOG_REQUESTS`, `HOARDSTUFF_REQUIRE_TWO_STEP` (`nobody`, `admins` or `everyone`), `HOARDSTUFF_BACKUP_EVERY` (`day`, `week` or `never`), `HOARDSTUFF_BACKUP_HOUR` (`0` to `23`), `HOARDSTUFF_BACKUP_KEEP`.

The ones for email are `HOARDSTUFF_MAIL_HOST`, `HOARDSTUFF_MAIL_SECURITY` (`starttls`, `tls` or `none`), `HOARDSTUFF_MAIL_PORT`, `HOARDSTUFF_MAIL_USER`, `HOARDSTUFF_MAIL_PASSWORD` and `HOARDSTUFF_MAIL_FROM`.

The ones for signing in elsewhere are `HOARDSTUFF_SSO_NAME`, `HOARDSTUFF_SSO_ISSUER`, `HOARDSTUFF_SSO_CLIENT_ID`, `HOARDSTUFF_SSO_CLIENT_SECRET`, `HOARDSTUFF_SSO_NEW_ACCOUNTS`, `HOARDSTUFF_SSO_BOTH_STEPS`, `HOARDSTUFF_GOOGLE_CLIENT_ID` and `HOARDSTUFF_GOOGLE_CLIENT_SECRET`.

## Keep secrets in files

Add `_FILE` to any `HOARDSTUFF_` name to read it from a file, such as a Docker secret: `HOARDSTUFF_TMDB_KEY_FILE=/run/secrets/tmdb`.
