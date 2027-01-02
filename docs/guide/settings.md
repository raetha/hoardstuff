# Settings

## In the browser

Whoever runs the server finds these under **Server settings**, in the menu that opens from their initial at the top right of every page. **Your account** links there too. The page has the server's name, its [language](themes.md#language), the time zone, a 12 or 24 hour clock, the currency symbol and code, whether anyone can make an account, whether people may make public links, who has to use [two-step sign-in](signing-in.md), for how many days a change [can be undone](collections.md#undo-a-change) (365, and 0 is for ever), how much room each person has for receipts and other files, and which country's Amazon [things](collections.md#its-page-at-amazon) and [wishes](wishes.md) link to (eBay follows it). [Where details come from](lookups.md), the [keys](keys.md) for that, and how often details and [market prices](values.md) are checked again are behind its **Services** button. [Certificates and proxies](https.md) are behind its **HTTPS and proxies** button, [email](#email) behind **Email**, [Authentik, Google and others](single-sign-on.md) behind **Signing in**, [backups](upkeep.md#backups) behind **Backups**, [keywords from pictures](#keywords-from-pictures) behind **Keywords from pictures**, and a [check of the database](upkeep.md#check-the-database) behind **Database**. The [types of collection](types.md#pick-the-types-of-your-server) people can start are in the **Marketplace**, in the same menu.

### Your own colours and logo

**Server settings → Colours and logo** makes HoardStuff look like yours.

- **Colours:** turn on **Give everyone the colours below**, and pick the top bar, the buttons and the background, once for light and once for dark pages. HoardStuff works out the colours of words and lines from them, so that they can always be read, and refuses a background that is too dark for the light version or too light for the dark one. People can't pick a [theme](themes.md) while this is on. They still choose between light and dark, and can switch to high contrast, which keeps your logo.
- **Logo:** upload one for light pages, one for dark pages, or both. PNG, WebP and JPEG work, up to 5 MB, and a square one with a see-through background looks best. It is also the icon in the browser's tab and on a phone's home screen. A logo by itself leaves people their themes.

With either of them, the bottom of each page says “Powered by HoardStuff”. The name at the top is **Name of this server**, under Server settings.

### Email

HoardStuff can send email through a Google account, or through a mail server that you have an account with. People can then [get a new password by themselves](signing-in.md#forgot-your-password), and new ones are invited by email. They also hear about [loans and invitations](signing-in.md#emails-you-get), as far as they want. Without it, everything else works. Accounts have an email address either way, and people can confirm theirs once this is set up.

1. Under **Server settings → HTTPS and proxies**, fill in the address people open. Links in emails start with it.
2. Under **Server settings → Email**, [connect a Google account](#a-google-account), or fill in the server, port and encryption that your provider's help pages give for sending mail with an app (SMTP), and an address to send from.
3. Save, and send yourself a test. If it fails, the page says why.

- **iCloud, Fastmail, Yahoo and others** want an app password, which you make in your account there, instead of your usual one. Gmail takes one too, if you'd rather not connect the account. Microsoft is moving Outlook.com and Microsoft 365 to that alone, so they may refuse a password.
- **A mail service** such as Amazon SES, Mailgun or Postmark suits a server with many people better, since personal accounts limit how much they send.
- **A mail server at home** can't be reached if you [closed off your home network](internet.md#keep-it-away-from-your-other-devices) with our script.

The password is kept in the database as it is, so use one that can only send mail. [Setting it in the container](#keep-secrets-in-files) keeps it out of there.

#### A Google account

With Gmail or Google Workspace, HoardStuff can send without a password. It can then send from the account, but not read what is in it. Google wants everyone who runs a server to register it once, which is free:

1. Open HoardStuff at its https address. The name has to end like one on the internet, such as `hoard.example.org`, but it doesn't have to be reachable from there. Google refuses `http://`, IP addresses and names such as `hoard.lan`.
2. Sign in to the [Google Cloud console](https://console.cloud.google.com/) with the account that should send, make a project, and turn on the [Gmail API](https://console.cloud.google.com/apis/library/gmail.googleapis.com) in it.
3. Under [Google Auth Platform](https://console.cloud.google.com/auth/overview), fill in what it asks. It wants to know who the app is for:
   - **Personal** is the simplest: only the account that makes the project can be connected. If Google doesn't let you use such a project here, take the next one.
   - **External** works for any account. Then choose **Publish app** under **Audience**. While it is still in testing, Google ends the connection after 7 days. You don't need to have the app verified: Google warns that it hasn't checked it, and you go on through **Advanced**.
   - **Internal** is there with Google Workspace, for accounts in your own organization.
4. Under **Clients**, make one of the kind **Web application**, with the redirect address that HoardStuff's Email page shows, such as `https://hoard.example.org/settings/email/google/back/`.
5. Copy its client ID and secret to the Email page, choose **Send through: A Google account**, and save.
6. Choose **Connect a Google account**, pick the account and agree. Then send yourself a test.

**Send from** can stay empty. Another address only works if it is set up in that Gmail account under **Send mail as**. Otherwise Gmail puts the account's own there.

The connection lasts until you choose **Disconnect** or take it away [at Google](https://myaccount.google.com/connections). Google also ends it when the account's password is changed, or after six months without any email. The Email page then says so, and you connect again. What HoardStuff has for it is kept in the database, as a password would be.

You can use the client that you made for [signing in with Google](single-sign-on.md#google) here too, unless one of them is Personal: give it both redirect addresses, and fill it in on both pages.

### Keywords from pictures

HoardStuff can look at the pictures of things that you describe yourself, and note what it recognizes, such as flowers, a ship or earrings. People then [find things by it](finding.md#what-is-in-the-picture). That is for art, jewelry, furniture, stamps and your own types: each [type](types.md) says whether it wants this, and the page lists those that do. The [scanner](adding.md#something-without-a-barcode) then also recognizes things without a barcode, of every type. It is off until you turn it on under **Keywords from pictures**.

- It needs no other container and no account, and doesn't use a graphics card.
- There are three sizes of the model to choose from. On photos they do about equally well. On abstract art a larger one finds clearly more: in our test with turtles made of colored shapes, they got the keyword "turtle" from the small model in 4 of 10 pictures, from the medium one in 8 and from the large one in nearly all.

  | Model | Downloaded once | Kept in `/data/models` | Free space to set up | Time for a picture | Extra memory while it looks |
  | --- | --- | --- | --- | --- | --- |
  | Small | 380 MB | 99 MB | 680 MB | 0.15 seconds | 200 MB |
  | Medium | 380 MB | 97 MB | 670 MB | 0.45 seconds | 200 MB |
  | Large | 1.8 GB | 450 MB | 2.4 GB | 2 seconds | 550 MB |

  The times are for one core of a server. We expect a Raspberry Pi to take about ten times as long. The page shows the same sizes, rounded up, beside the room there is on your disk. A model that there is no room for can't be turned on.
- **Search pictures for any phrase** is a second switch. People can then [search for anything](finding.md#any-phrase), such as "a woman reading a book", and not only for the keywords. It needs the other half of the model you chose, on top of the first:

  | Model | Downloaded once | Kept in `/data/models` | Free space to set up | Time for a new phrase | Extra memory while it reads |
  | --- | --- | --- | --- | --- | --- |
  | Small | 1.2 GB | 300 MB | 1.7 GB | 1 second | 200 MB |
  | Medium | 1.2 GB | 300 MB | 1.7 GB | 1 second | 200 MB |
  | Large | 2.9 GB | 740 MB | 3.8 GB | 6 seconds | 550 MB |

  Searching for the same phrase again takes no time. Turning the switch off deletes that half and gives its space back.
- You can change the model later. It then goes through all pictures again, and the keywords that are there stay until then.
- No picture leaves your server.
- It works in the background, for up to half a minute at a time.
- When an update brings a better model or better words, it goes through all pictures again by itself. The keywords that are there stay until then, and what someone took away stays away.
- Backups leave the model out, since it can be downloaded again. Turning it off hides the keywords and keeps them for when you turn it on again.

#### Which model to choose

| Your server | Choose | Search for any phrase |
| --- | --- | --- |
| A Raspberry Pi, an older NAS or another small computer | Small | Leave it off at first. A new phrase may take 10 seconds or more |
| A home server or a mini PC | Medium | Yes, if you have the space |
| A server with memory and processor time to spare, and a lot of art | Large | Yes. A new phrase takes some seconds |

- **What you collect counts too.** For photos, jewelry, stamps and paintings of things as they look, the small model does about as well as the others. The larger ones pay off for abstract art.
- **For searching for phrases, medium is a good middle.** It needs no more than small and was as quick in our test. Large was surer about abstract art, but not better at every phrase, and it takes about six times as long.
- **We haven't tried a Raspberry Pi.** Going by other work it takes about ten times as long as the server we measured on. With the large model that would be 20 seconds for each picture and a minute for each new phrase, so we advise against it there.
- **Memory:** the tables above say what a model takes while it works. If your server has less than 2 GB, or runs much else, stay with small.
- **You can start small.** Changing the model later costs a new download and some time in the background, and nothing you or others filled in.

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
| `HOARDSTUFF_UNSIGNED_PLUGINS` | `false` | Lets an administrator add [services and features that nobody checked](marketplace.md#add-a-package-from-a-file). Their code can do anything on your server. |
| `HOARDSTUFF_DATABASE_URL` | what you chose at the first start | `postgres://user:password@host/name` or `mariadb://user:password@host/name`. Write special characters in the password as `%40` and so on. For one on another machine, [have the connection encrypted](encryption.md#a-database-on-another-machine). |
| `HOARDSTUFF_REDIS_URL` | | `redis://host:6379`, for Redis or Valkey. Only needed with more than one worker, whichever database you use: see [Workers and Valkey](install.md#workers-and-valkey). |
| `HOARDSTUFF_ALLOWED_HOSTS` | `*` | Host names to answer to, separated by commas. |
| `HOARDSTUFF_WORKERS`, `HOARDSTUFF_THREADS` | `1`, `16` | How many copies of HoardStuff answer people, and how many requests each takes at once. One worker is right for most homes, and more than one needs Redis or Valkey: see [Workers and Valkey](install.md#workers-and-valkey). |
| `HOARDSTUFF_SECRET_KEY` | made on first start | Signs links and forms. Kept in `/data/secret_key`, and never in a backup. |
| `HOARDSTUFF_LOG_LEVEL` | `INFO` | `DEBUG` to `ERROR`. |
| `PUID`, `PGID` | `1000` | Who owns the files in `/data` on the host. |
| `TZ` | `UTC` | Time zone of the log, and of everything else until you pick one in the browser. |

The Compose files pass on only some of these. Add the others under `environment:`.

## Fix a browser setting in the container

Everything on the Server settings pages has a variable too, and so do the [features that are part of HoardStuff](marketplace.md#lists-wish-lists-and-loans). The logo is the exception. One that is set there can't be changed in the browser, and colours look like `#1f1428`: `HOARDSTUFF_SITE_NAME`, `HOARDSTUFF_LANGUAGE` (`en`), `HOARDSTUFF_TIME_ZONE` (such as `Europe/Amsterdam`), `HOARDSTUFF_HOURS` (`12` or `24`), `HOARDSTUFF_CURRENCY`, `HOARDSTUFF_CURRENCY_CODE`, `HOARDSTUFF_SITE_COLORS`, `HOARDSTUFF_LIGHT_BAR`, `HOARDSTUFF_LIGHT_BUTTONS`, `HOARDSTUFF_LIGHT_BACKGROUND`, `HOARDSTUFF_DARK_BAR`, `HOARDSTUFF_DARK_BUTTONS`, `HOARDSTUFF_DARK_BACKGROUND`, `HOARDSTUFF_OPEN_SIGNUP`, `HOARDSTUFF_PUBLIC_LINKS`, `HOARDSTUFF_MARKETPLACE`, `HOARDSTUFF_LISTS`, `HOARDSTUFF_WISH_LISTS`, `HOARDSTUFF_LOANS`, `HOARDSTUFF_HISTORY_DAYS`, `HOARDSTUFF_FILES_MB`, `HOARDSTUFF_TMDB_KEY`, `HOARDSTUFF_BGG_TOKEN`, `HOARDSTUFF_IGDB_CLIENT_ID`, `HOARDSTUFF_IGDB_CLIENT_SECRET`, `HOARDSTUFF_DISCOGS_CLIENT_ID`, `HOARDSTUFF_DISCOGS_CLIENT_SECRET`, `HOARDSTUFF_BRICKSET_KEY`, `HOARDSTUFF_REBRICKABLE_KEY`, `HOARDSTUFF_GOOGLE_BOOKS_KEY`, `HOARDSTUFF_REFRESH_DAYS`, `HOARDSTUFF_PRICE_DAYS`, `HOARDSTUFF_AMAZON_SITE`, `HOARDSTUFF_KEYWORDS`, `HOARDSTUFF_KEYWORDS_MODEL` (`small`, `medium` or `large`), `HOARDSTUFF_PICTURE_SEARCH`, `HOARDSTUFF_LOOKUP_CONTACT`, `HOARDSTUFF_URL`, `HOARDSTUFF_LETS_ENCRYPT`, `HOARDSTUFF_HTTPS_ONLY`, `HOARDSTUFF_TRUSTED_PROXIES`, `HOARDSTUFF_LOG_REQUESTS`, `HOARDSTUFF_REQUIRE_TWO_STEP` (`nobody`, `admins` or `everyone`), `HOARDSTUFF_BACKUP_EVERY` (`day`, `week` or `never`), `HOARDSTUFF_BACKUP_HOUR` (`0` to `23`), `HOARDSTUFF_BACKUP_KEEP`.

The ones for email are `HOARDSTUFF_MAIL_THROUGH` (`server` or `google`), `HOARDSTUFF_MAIL_GOOGLE_ID`, `HOARDSTUFF_MAIL_GOOGLE_SECRET`, `HOARDSTUFF_MAIL_HOST`, `HOARDSTUFF_MAIL_SECURITY` (`starttls`, `tls` or `none`), `HOARDSTUFF_MAIL_PORT`, `HOARDSTUFF_MAIL_USER`, `HOARDSTUFF_MAIL_PASSWORD` and `HOARDSTUFF_MAIL_FROM`. A Google account is always connected in the browser.

The ones for signing in elsewhere are `HOARDSTUFF_SSO_NAME`, `HOARDSTUFF_SSO_ISSUER`, `HOARDSTUFF_SSO_CLIENT_ID`, `HOARDSTUFF_SSO_CLIENT_SECRET`, `HOARDSTUFF_SSO_NEW_ACCOUNTS`, `HOARDSTUFF_SSO_BOTH_STEPS`, `HOARDSTUFF_GOOGLE_CLIENT_ID` and `HOARDSTUFF_GOOGLE_CLIENT_SECRET`.

## Keep secrets in files

Add `_FILE` to any `HOARDSTUFF_` name to read it from a file, such as a Docker secret: `HOARDSTUFF_TMDB_KEY_FILE=/run/secrets/tmdb`.
