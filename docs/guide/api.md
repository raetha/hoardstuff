# Your own programs

HoardStuff has an API, so that other programs can read what is in your collections: a dashboard such as Home Assistant, a script of your own, or an app that someone makes. A program gets in with a **token**, and sees exactly what you see on the pages. What others keep from you, such as what they paid, it can't see either.

This is for people who write programs, or set one up that asks for a token. It only reads for now. Changing things comes next.

## Make a token

1. Open **Your account** and go to **Other programs**.
2. Choose **Make a token**, and say what it is for.
3. Choose how long it works.
4. Copy the token into the program. It is shown once.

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

## Good to know

- **Types you don't know.** A server can have types from the marketplace, and types that people made. A collection says which fields its things have, with a `kind` for each. Show a kind you don't know as text, and your program works with types that don't exist yet.
- **Words and labels.** What HoardStuff keeps is in English, such as `Hardcover`. Where people read it, there is a `label` beside the `value`, in their language. Compare and send the `value`.
- **What isn't there.** When you may not know what a thing cost, `price` is left out and `withheld` is true. That is different from `null`, which means that nobody filled it in.
- **Errors** have a `code` that always stays the same, and a `detail` for people.
- **A filter that doesn't exist** is an error. It is never left out without a word, since you would then get everything.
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
