# Your own programs

HoardStuff has an API, so that other programs can read what is in your collections, and change it if you let them: a dashboard such as Home Assistant, a script of your own, or an app that someone makes. A program gets in with a **token**, and sees exactly what you see on the pages. What others keep from you, such as what they paid, it can't see either.

This is for people who write programs, or set one up that asks for a token.

## Make a token

1. Open **Your account** and go to **Other programs**.
2. Choose **Make a token**, and say what it is for.
3. Choose whether it may only look, or also change what you can change. A dashboard only has to look.
4. Choose how long it works.
5. Copy the token into the program. It is shown once.

Make one for each program. Then you can remove one without locking out the others.

A token is like a password: whoever has it gets in as you, without your second step. It can't change your account, who you share with or the server's settings, and it doesn't open any page. It goes on working after you change your password, so remove it on the same page when you don't trust it any more. You get an email when one is made.

Use https when the program isn't on the same machine or network as your server. Without it, anyone in between can read the token.

## The first question

Put the token in a header. This asks who you are:

```sh
curl -H "Authorization: Bearer hoard_your-token" https://hoard.example.org/api/v1/
```

```json
{
  "name": "HoardStuff",
  "server": "0b6f4a52-6c0e-4d5e-9a0b-3f0f5a3c7a11",
  "version": "0.1.0",
  "you": {"id": 1, "name": "Robin"},
  "may_change": false,
  "language": "en",
  "currency": "€",
  "features": ["lists", "wish-lists", "loans", "coin-books", "decks"]
}
```

`server` stays the same when the address of your server changes, so a program can tell that it is still the same one.

## What you can ask

| Address | What it gives |
| --- | --- |
| `/api/v1/summary` | Everything in a few numbers: things, copies, what they are worth, and loans. Made for dashboards |
| `/api/v1/collections` | The collections you can see |
| `/api/v1/collections/3` | One of them, with every field that its things can have |
| `/api/v1/items?q=hobbit` | A search. All that the search page can filter by works here too |
| `/api/v1/items/filters` | What you can filter by, with how many things each value leaves |
| `/api/v1/items/12` | One thing, with its pictures |
| `/api/v1/places` | Your places, and how much is in each |
| `/api/v1/tags?code=0042` | What a sticker, label or NFC tag is on |
| `/api/v1/loans` | Who has what now, what you have from others, and who asks for something |
| `/api/v1/lists` | Your lists and favorites, and those that others share with you. `/lists/4/items` has what is in one |
| `/api/v1/wish-lists` | Wish lists, yours and others'. `/wish-lists/2/wishes` has what is on one |
| `/api/v1/lookup?collection=3&q=9780261102217` | What the sources know, by barcode, ISBN or words |
| `/api/v1/lookup/barcode?code=9780261102217` | What a barcode is on, and which of your collections it fits |
| `/api/v1/types` | The types on this server, and their fields |

[Every address, with all it takes and gives](https://raetha.github.io/hoardstuff/guide/api-reference.html), is made from the code, so it is never behind. The same is on your own server as an [OpenAPI](https://www.openapis.org/) 3.1 description, at `/api/v1/openapi.json`. Programs such as Postman, Bruno and Swagger UI read it, and can make code from it in most languages.

## A search in Python

```python
import requests

server = "https://hoard.example.org"
headers = {"Authorization": "Bearer hoard_your-token"}

address = "/api/v1/items?type=books&from.year=1950&sort=old"
while address:
    found = requests.get(server + address, headers=headers, timeout=30)
    found.raise_for_status()
    page = found.json()
    for thing in page["items"]:
        print(thing["year"], thing["title"], thing["details"].get("format"))
    address = page["next"]
```

## Changing things

This needs a token that may change things. Send JSON, and only the parts that change:

```sh
curl -X PATCH https://hoard.example.org/api/v1/items/12 \
  -H "Authorization: Bearer hoard_your-token" -H "Content-Type: application/json" \
  -d '{"condition": "good", "details": {"pages": 310}}'
```

The answer has the thing as it is now, what happened in words, and the number of the `change`:

```json
{"item": {"id": 12, "title": "The Hobbit"}, "says": "Saved.", "change": 845}
```

| Ask with | Address | What it does |
| --- | --- | --- |
| `POST` | `/api/v1/collections/3/items` | Adds a thing |
| `POST` | `/api/v1/collections/3/items/from-lookup` | Adds something that was looked up |
| `PATCH` | `/api/v1/items/12` | Changes it, also whose it is and where |
| `POST` | `/api/v1/items/12/place` | Says where it is, in a family also for what isn't yours |
| `POST` | `/api/v1/items/12/move` | Moves it to another collection |
| `DELETE` | `/api/v1/items/12` | Puts it in the bin |
| `POST` | `/api/v1/items/12/remove` | Says that it was sold, given away or lost |
| `POST` | `/api/v1/items/12/put-back` | Takes it out of the bin, or back after it was let go |
| `POST` | `/api/v1/items/12/pictures` | Adds a picture, sent as a form with a file |
| `PATCH` | `/api/v1/items/12/yours` | Notes how far you are, and what you think of it |
| `POST` | `/api/v1/items/12/files` | Gives it a file, such as its receipt, sent as a form |
| `POST` | `/api/v1/items/12/tags` | Puts the code of a sticker on it, or has one made for a label. `/places/5/tags` does it for a box |
| `POST` | `/api/v1/items/12/goes-with` | Says what it goes with, such as the game of an expansion |
| `POST` | `/api/v1/items/12/refresh` | Asks its source again |
| `POST` | `/api/v1/items/change` | Changes the same details of up to 2000 things. `/items/move` and `/items/remove` take several too |
| `POST` | `/api/v1/collections` | Starts a collection. `PATCH` on `/collections/3` changes its name and color |
| `POST` | `/api/v1/items/12/copies` | Counts more copies. `/apart` takes one out, to say how it differs |
| `POST` | `/api/v1/items/12/contents` | Puts things in a box set |
| `POST` | `/api/v1/places` | Adds a place |
| `POST` | `/api/v1/items/12/lend` | Notes who borrows it. `/loans/7/back` says that it is home again |
| `POST` | `/api/v1/items/12/ask` | Asks its owner to lend it |
| `PUT` | `/api/v1/items/12/favorite` | Puts it in your favorites |
| `POST` | `/api/v1/lists/4/items` | Puts things in a list |
| `POST` | `/api/v1/wish-lists/2/wishes` | Puts something on your wish list |
| `POST` | `/api/v1/wish-lists/2/wishes/9/gift` | Marks that you will give it. The list's owner isn't told, not even that the list has any |
| `POST` | `/api/v1/changes/845/undo` | Undoes a change |

What you can't do on the pages, a program can't do for you either. Who something is shared with, deleting a whole collection, accounts and settings are only on the pages. It shows among the recent changes, under your name.

To add something by its barcode, look it up first. Each result has a `found`, a text that you send back to add it:

```sh
curl -X POST https://hoard.example.org/api/v1/collections/3/items/from-lookup \
  -H "Authorization: Bearer hoard_your-token" -H "Content-Type: application/json" \
  -d '{"found": "the text from the lookup"}'
```

Its cover and the last details come by themselves, a little later. A lookup asks other websites, so it can take some seconds.

A part that doesn't exist, or a value that can't be used, is an error, and then nothing is saved. `fields` says what is wrong with each part.

## An app that people sign in to

An app for others shouldn't ask people to copy a token. It can send them to a page of their own HoardStuff instead, where they sign in and say yes. This is OAuth 2.0 with PKCE, and most languages have a library for it, such as AppAuth for phones.

1. Ask for the address of someone's server. `/.well-known/oauth-authorization-server` there says where everything is.
2. Tell the server what the app is called and where answers go, by sending `{"client_name": "My app", "redirect_uris": ["com.example.app:/back"]}` to the `registration_endpoint`. Keep the `client_id` that comes back, for this server.
3. Open the `authorization_endpoint` in the phone's browser, not in a window of the app, with the scope `read`, or `read change`.
4. The answer comes to your address with a `code`. Trade it at the `token_endpoint` within 5 minutes.
5. Use the `access_token` like any other. It works for an hour. Then the `refresh_token` gets you new ones of both.

An answer can go to an `https` address, to `http` on `127.0.0.1` with any port, or to a scheme of the app itself that has a dot in it. There is no client secret, since an app can't keep one.

Keep the new refresh token each time. If the answer with it got lost, ask again with the old one. Once the new token was used, the old one only works for whoever stole it, so then the app is locked out and has to ask the person again. So ask for a new one from one place in the app, and never twice at once.

People see the app under **Other programs** in Your account, and can remove it there. Someone may also choose that it can only look: then the `scope` in the answer is just `read`. When they sign out in the app, send its token to the `revocation_endpoint`.

## Good to know

- **Types you don't know.** A server can have types from the marketplace, and types that people made. A collection says which fields its things have, with a `kind` for each. Show a kind you don't know as text, and your program works with types that don't exist yet.
- **What plugins add** to the page of a thing is in its `plugins`, and what they add to the first page is in `plugins` of `/summary`, each by the name of the plugin. What is in there is up to each plugin, so look only for those you know.
- **Words and labels.** What HoardStuff keeps is in English, such as `Hardcover`. Where people read it, there is a `label` beside the `value`, in their language. Compare and send the `value`.
- **What isn't there.** When you may not know what a thing cost, `price` is left out and `withheld` is true. That is different from `null`, which means that nobody filled it in.
- **Errors** have a `code` that always stays the same, and a `detail` for people.
- **A filter that doesn't exist** is an error. It is never left out without a word, since you would then get everything.
- **What a server doesn't have.** Loans, lists and wish lists can each be turned off. Then their addresses answer 404 with the code `turned_off`, and `features` at `/api/v1/` leaves them out.
- **Asking often.** Send the `ETag` of an answer back as `If-None-Match`. While nothing changed, you get an empty answer with the status 304.
- **New versions.** Answers can get more parts at any time, so ignore what you don't know. What is there stays as it is for as long as the address says `v1`.
- **Not from a web page.** The API doesn't let scripts on other websites in, and being signed in in your browser counts for nothing there.

## Keeping a copy

An app that works without a connection keeps a copy, and has to find out what changed. `/api/v1/collections/3/versions` gives the version of every thing in a collection:

```json
{"versions": {"12": "5d41402abc4b2a76b9719d91", "15": "7d793037a0760186574b0282"}}
```

1. Compare them with the versions you kept.
2. Fetch what is new or different, up to 200 at a time: `/api/v1/items?ids=12,15`.
3. Drop what isn't in the list any more. It was removed or moved, or isn't shared with you now.

This also finds what changed for you alone, such as a price that you may not see any more.

### Changes made without a connection

An app can let people change its copy, and send that later. Two things can go wrong then, and there is an answer to each.

**Someone else changed the same thing meanwhile.** Send what the app last saw in `was`, for the parts that it changes:

```json
{"title": "The Hobbit", "was": {"title": "Hobbit"}}
```

If the title is something else by now, nothing is saved. The answer has the status 409 and the code `changed_since`, with what it is in `now`, so that the app can ask which one to keep. Changes to other parts don't get in the way. Without `was`, the last one to send a change wins.

**The answer got lost.** An app can't tell whether what it sent came through. Changing or removing something twice does no harm, but adding it twice does. So send a new UUID in the header `Idempotency-Key` with each `POST`, and ask again with the same one. It is done once, and you get the same answer. This works for 30 days.
