# Getting keys

HoardStuff looks things up at other services. Several of those want to know who is asking, so they give each person a **key**: a long row of letters and digits, a bit like a library card number. You get it at the service, copy it, and paste it into HoardStuff once.

You don't need all of these. Start with the type you collect:

| You collect | Get a key for | What it costs | How much work |
| --- | --- | --- | --- |
| DVDs and Blu-rays | [TMDB](#tmdb): posters, cast, running times | Free for personal use | A form |
| Video games | [IGDB](#igdb): box art, series, summary | Free for personal use | The most steps |
| Board games | [BoardGameGeek](#boardgamegeek): box art, complexity | Free for non-commercial use | A form, then waiting a week or more |
| Comics | [Metron](#metron): covers, variants | Free | An account and two clicks |
| LEGO sets | [Brickset](#brickset): barcodes, ages, larger pictures | Free | A form |
| LEGO sets | [Rebrickable](#rebrickable): only for linking accounts | Free | An account and a click |
| Music | [Discogs](#discogs): pressings that MusicBrainz doesn't have, and linking your account | Free | A short form |
| Books | [Google Books](#google-books): more requests | Free | Several steps, and you can do without |

These say what things are [worth](values.md#market-prices), and each person needs a key of their own for them:

| You collect | Get a key for | What it costs |
| --- | --- | --- |
| Video games | [PriceCharting](#pricecharting) | A paid subscription |
| LEGO sets | [BrickEconomy](#brickeconomy) | A paid membership |
| Coins | [Numista](#numista) | Free |

Everything else works [without a key](lookups.md). Sending email through a Google account needs something like a key too: [its steps](settings.md#a-google-account) are with the email settings.

## Where to paste a key

Open **Your account → Data sources**, find the service, paste the key and choose **Save** at the bottom.

- **Most keys work for everyone on the server,** so only one person has to get them: whoever runs it. The others see there which sources are on, and have nothing to enter.
- **Some of those also let people link their accounts.** With a key for Discogs, Brickset or Rebrickable, everyone else [only signs in](linking.md#what-each-service-asks-of-you).
- **Three keys are yours alone:** PriceCharting, BrickEconomy and Numista. Everyone has a box for those, also whoever runs the server.
- **Metron can be either.** One token for the server will do for a household or a few friends. Anyone can also enter their own, which is then used for them.

A key is a kind of password. Don't put it in an email or a screenshot. HoardStuff shows only its last four characters once it is saved.

## Words you will meet

These services made their pages for programmers. You don't have to be one: you only register HoardStuff as "your app".

- **API:** the way one program asks another for something. "API access" is what you are after.
- **Application** or **app:** the program that will ask. For you that is HoardStuff.
- **Token** or **API key:** two names for the key.
- **Client ID** and **client secret:** a key in two parts, like a username and a password. HoardStuff needs both.
- **Redirect URL** or **callback URL:** where a website sends people after they sign in. HoardStuff doesn't use it here. The steps say what to enter when a form insists.
- **Commercial:** whether you make money with it. At home you don't.

When a form asks for the website of your app and you have none, enter `https://github.com/raetha/hoardstuff`.

## TMDB

For films and series on disc. Do this on a computer: TMDB says its pages for this don't work well on a phone.

1. [Make an account at TMDB](https://www.themoviedb.org/signup), and choose the link in the email it sends you. The key doesn't work before that.
2. Signed in, open [the API page in your settings](https://www.themoviedb.org/settings/api). You also get there by choosing your picture at the top right, then **Settings**, then **API**.
3. Choose to request an API key. If it asks for a type, choose **Developer**, which is the one for personal use.
4. Read and accept the terms.
5. Fill in the form. As the name, enter `HoardStuff`. As the summary, something like `Looks up details and posters for the films I own, on my own server at home.` It may also ask for your name and address.
6. The page then shows an **API Key** and a longer **API Read Access Token**. Copy either one: HoardStuff takes both.
7. [Paste it](#where-to-paste-a-key) in the box for TMDB.

## IGDB

For video games. IGDB belongs to Twitch, the site for watching people play, so its key comes from there. You don't have to stream or watch anything.

1. [Make an account at Twitch](https://www.twitch.tv/signup), or sign in to the one you have.
2. Turn on two-factor authentication there: in Twitch's **Settings**, under **Security and Privacy**. It wants your phone number for that. You can't go on without it.
3. Open the [Twitch developer console](https://dev.twitch.tv/console/apps) and sign in with the same account.
4. Choose **Register Your Application**, and fill in the form:
    - **Name:** has to be one that nobody else has used, so add something of your own, such as `hoardstuff-attic-4821`. If nothing happens when you save, the name is probably taken.
    - **OAuth Redirect URLs:** `http://localhost`
    - **Category:** **Application Integration**
    - **Client Type:** **Confidential**. With the other one you don't get a secret.
5. Show that you aren't a robot, and choose **Create**.
6. Find it in the list and choose **Manage**.
7. Copy the **Client ID**, and [paste it](#where-to-paste-a-key) in the box for IGDB's client ID.
8. Back at Twitch, choose **New Secret**. Copy it straight away, and paste it in the box for the client secret.
9. Save.

Each time you choose **New Secret**, the one before stops working.

## BoardGameGeek

For board games. People at BoardGameGeek look at each request themselves, and say that it can take a week or more. Until then your games come from Wikidata, and you lose nothing by adding them already.

1. [Make an account at BoardGameGeek](https://boardgamegeek.com/join), or sign in.
2. Open [your applications](https://boardgamegeek.com/applications) and choose the button to create one.
3. Choose **non-commercial**, and say what it is for. For example: `HoardStuff, on my own server at home. It looks up the board games my family owns, and shows their details to us.`
4. Send it and wait for the answer.
5. Once it is approved, open [the same page](https://boardgamegeek.com/applications) again and choose **Tokens** beside your application. Make a token there and copy it.
6. [Paste it](#where-to-paste-a-key) in the box for BoardGameGeek.

BoardGameGeek has its own page about this: [Using the XML API](https://boardgamegeek.com/using_the_xml_api).

## Metron

For comics. One token, from whoever runs the server, will do for a household or a few friends. Metron wants the users of anything larger to have an account each. To sync a comics collection, everyone needs their own anyway.

1. [Make an account at Metron](https://metron.cloud), or sign in.
2. Open your profile page there and choose **API Tokens**. That is [this page](https://metron.cloud/accounts/tokens/).
3. Enter a name to recognise it by, such as `HoardStuff`, and choose **Generate Token**.
4. Copy the token straight away. Metron shows it only once.
5. [Paste it](#where-to-paste-a-key) in the box for Metron.

Lost it before you pasted it? Remove it on the same page and make another. A token works until you remove it. The same one also [keeps a collection in step](linking.md#metron) with Metron.

## Brickset

For LEGO sets.

1. Open [Brickset's form for a key](https://brickset.com/tools/webservices/requestkey).
2. Enter your name and email address.
3. As the platform, enter `Web`. As the name of the app, `HoardStuff`.
4. Say what you will use it for. For example: `To look up the LEGO sets my family owns, on my own server at home.`
5. Choose **Submit**. Brickset doesn't say whether the key shows on the page or comes by email, so look in both places.
6. [Paste it](#where-to-paste-a-key) in the box for Brickset.

A key is good for 100 searches a day. The same one also lets everyone on the server [link their Brickset account](linking.md#lego-sets) with just their username and password. That takes 24 of the 100 for each of them.

## Rebrickable

For LEGO sets, and only to link accounts there. Looking sets up needs no key. One key from whoever runs the server does for everyone.

1. [Make an account at Rebrickable](https://rebrickable.com), or sign in to the one you have.
2. Open your **Settings** there, and then **API**.
3. Make a key, and copy it.
4. [Paste it](#where-to-paste-a-key) in the box for Rebrickable. Everyone can then [link their account](linking.md#lego-sets) with just their username and password there.

You don't run the server, and it has no key? Then open your LEGO collection, choose **Sync**, and paste yours under Rebrickable.

## Discogs

For music. There are two kinds, both made on the same page. Which one you need depends on who it is for.

**For looking things up,** and so that everyone on the server can link their Discogs account by saying yes there:

1. [Make an account at Discogs](https://www.discogs.com), or sign in to the one you have.
2. Open [the page for developers](https://www.discogs.com/settings/developers) in your settings there.
3. Choose **Create an application**. Any name will do, such as `HoardStuff`, and the callback URL can stay empty.
4. Copy the **Consumer Key** and the **Consumer Secret**, and [paste them](#where-to-paste-a-key) in the two boxes for Discogs.

**For linking only your own account,** when the server has no Discogs key:

1. Signed in at Discogs, open [the same page](https://www.discogs.com/settings/developers).
2. Choose **Generate new token**, and copy what appears.
3. In HoardStuff, open your music collection, choose **Sync**, and paste it under Discogs. More in [Link your accounts](linking.md#discogs).

## Google Books

For books. HoardStuff already asks Google Books without a key when Open Library doesn't know one. It is just often too busy to answer then. So skip this unless you see that a lot.

1. Open the [Google Cloud console](https://console.cloud.google.com) and sign in with a Google account. The first time, you accept its terms.
2. Make a project, which is a folder for what you set up here: choose the list of projects at the top, then **New project**. Call it `HoardStuff`, and make sure it is the one chosen at the top afterwards.
3. Open the [API Library](https://console.cloud.google.com/apis/library), search for **Books API**, open it and choose **Enable**.
4. Open [Credentials](https://console.cloud.google.com/apis/credentials), choose **Create credentials**, then **API key**.
5. Google wants you to say what the key is for. Under **API restrictions**, choose **Books API**. Leave **Authenticate API calls through a service account** off.
6. Choose **Create**, and copy the key it shows.
7. [Paste it](#where-to-paste-a-key) in the box for Google Books.

## PriceCharting

For what video games are worth. This costs money: only its **Legendary** subscription includes it.

1. [See what it costs](https://www.pricecharting.com/pricecharting-pro), and subscribe if it is worth it to you.
2. Signed in there, open [your subscription](https://www.pricecharting.com/subscriptions) and choose **API/Download**.
3. Copy the token, which has 40 characters.
4. Paste it in the box for PriceCharting under **Your account → Data sources**.

## BrickEconomy

For what LEGO sets are worth. This costs money: it comes with the Premium membership.

1. Sign up at BrickEconomy, and choose **Subscribe** on [its page about Premium](https://www.brickeconomy.com/premium).
2. Open [your API page](https://www.brickeconomy.com/my-api) and copy the key. If there is none yet, make one there.
3. Leave write access off. HoardStuff only reads.
4. Paste it in the box for BrickEconomy under **Your account → Data sources**.

A key is good for 100 sets a day.

## Numista

For what coins are worth.

1. [Make an account at Numista](https://en.numista.com), or sign in.
2. Open [its page about the API](https://en.numista.com/api/index.php) and choose **Activate API access**.
3. Choose the **free plan**. It needs no credit card.
4. Copy the API key it gives you. HoardStuff doesn't need the client ID or client name beside it.
5. Paste it in the box for Numista under **Your account → Data sources**.

The free plan is good for 2,000 requests a month, or about 250 coins a week.

## If it doesn't work

- **Copy it again.** A space or a missing last character is the usual reason.
- **Wait a little.** A key you just made may be refused at first. Try again after ten minutes or so.
- **Look for a second step** at the service: an email to confirm, or an application still waiting for approval.
- **Check the right box.** IGDB's client ID and secret are easily swapped.
- **Do you see a key from before?** People and families could once have a key of their own for every service. Such a key still works for them until the server has one. Under **Data sources** you can remove yours, or, if you run the server, make it the one for everyone.
- When a source can't answer, the page where you look something up says so.

## How we checked these steps

On 24 December 2026, against what each service writes about it. Most of the pages where you make a key only open when you are signed in, so we couldn't see those ourselves.

- **From the service's own pages:** Metron, BoardGameGeek, Google Books, PriceCharting, BrickEconomy, and most of IGDB.
- **Partly from what others wrote:** the form at TMDB, the names of the buttons at Discogs, and which category to choose at Twitch.
- **Not sure:** how the key reaches you at Brickset, what the page for a key looks like at Rebrickable, and what Numista shows after you choose the free plan.

Does a page look different? [Tell us](https://github.com/raetha/hoardstuff/issues), and we will correct it.
