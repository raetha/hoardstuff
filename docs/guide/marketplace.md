# The marketplace

HoardStuff is made of packages: the types of collections, the themes, the services that details come from, and features such as decks and the card scanner. All of ours come with it, so there is nothing to download first, but on a new server all of them are off. You turn on what you want in the setup steps, or here later. Newer versions and new packages come from here too.

Whoever runs the server finds it as **Marketplace** in the menu that opens from their initial at the top right of every page. Until something is on, people can still start collections of [types they make themselves](types.md#your-own-types).

| Section | What is in it | Holds code |
| --- | --- | --- |
| Collections | Types such as books, and what adds to one, such as Magic among card games | No |
| Features | Lists, wish lists and loans, which are part of HoardStuff. Decks, coin books, stamp books, scanning cards, keywords from pictures | Yes |
| Services | Where details and prices come from, and what you can import from or sync with | Yes |
| Themes | Colours for light and dark | No |

Everything has an icon, which also stands beside your collections and where you choose a type. A service has its own if it lets others show that, and otherwise the first letter of its name. A theme shows the top of a page in its colours, and opens with a sample page, both in light and in dark.

## Turn something on or off

Search by name, by what it does or by the type it is for, open it and choose **Turn off** or **Turn on**. HoardStuff then starts again by itself, which takes a few seconds. Nobody is signed out.

- A **type** that is off can't be chosen for a new collection. Collections of it stay as they are.
- What people made with a **feature**, such as decks, stays and is there again when you turn it on, unless you [choose to delete it](#delete-what-something-left).
- A **service** that is off is never asked for anything. What it filled in before stays.
- Whoever uses a **theme** that is off gets the one of the server.

Turn on a type, and HoardStuff offers the features and services that go with it.

To change many at once, choose **Turn several on or off**, tick what you want and choose **Save**. HoardStuff then starts again only once. It also says how many collections there are of each type, and what people keep with each feature.

Types that [someone here made](types.md#your-own-types) stand below the others, with a button of their own. They come with no versions, and whoever made one can always use it.

Some types have more within them: Magic, Pokémon and Yu-Gi-Oh! stand under **Card games**. Each can be on or off by itself. Turn one on, and the type it adds to comes on with it.

## Delete what something left

When you turn off a feature or a service, its page says how much people kept with it, and asks what to do with that. **Keep it** is chosen for you: it is all there again once you turn it on. **Delete it, for everyone and for good** is for something you tried and don't want.

- It deletes what everyone here kept with it, not only yours: decks, lists, loans, or the accounts people linked and the keys for a service. Files that it downloaded go too. Undo doesn't bring any of it back, only a [backup](upkeep.md) from before.
- Your collections and what is in them stay as they are. So do the details and pictures that a service filled in, and collections of a type that you turn off.
- If you kept it, you can still change your mind: open its page and choose **Delete what is left**.
- **Turn several on or off** always keeps everything.
- For something that was removed from the server, the marketplace says at the bottom what is left of it.

## What an update brings

A type, feature, service or theme that is new in a version of HoardStuff is off until you turn it on. What you had on stays on. That also goes for a server from before everything started off, and for a [backup](upkeep.md) of one.

## Features that ask websites by themselves

A feature that asks other websites by itself is never ticked for you, also not along with something else. One that comes with HoardStuff does that: **About the makers**. It says on the page of a thing who wrote, sang, directed or painted it, with a link to Wikipedia, and has a part on the home page for birthdays this week.

To find them, your server sends the names of the makers in everyone's collections to Wikidata, without saying who has what. It asks about up to 100 names every six hours, so a big collection takes some days. Names that fit more than one person are left out, and so are some that Wikidata describes differently.

Its page in the marketplace says when it last looked, and whether that went well.

## Lists, wish lists and loans

[Lists and favorites](lists.md), [wish lists](wishes.md) and [loans](lending.md) are part of HoardStuff itself, so there is nothing to update or add. You turn each of them on or off for everyone on your server, and it counts at once.

Turning one off hides it, and deletes nothing unless you choose so:

- It is gone from the menu, the home page, the pages of things and the search.
- Public links to lists and wish lists stop working. The same links work again once it is on.
- Nobody gets a reminder to bring something back, and shops aren't asked for prices. Turn loans on again, and reminders go out for what is late by then.
- Exports, backups and deleting an account still cover everything that is there.

Its page first says what there is now, such as how many loans are open, how many lists have a public link and how many gifts are marked. It never says whose. Gifts on your own wish lists aren't counted, so that they stay a surprise.

A plugin that keeps something, such as Decks, says in the same way how much there is.

## What a package can do

Every feature and service says on its page what it can do, such as "Reads where things are kept" or "Asks these websites: api.scryfall.com". One that works by itself also says what it reads of everyone's things for that. Types and themes hold no code, so they can't do anything.

**That is what it says of itself, and a check, not a wall.** Before something is signed, its code is checked against what it says, by a program and by whoever reads it. HoardStuff also refuses what a feature or service didn't ask for. But its code runs inside HoardStuff, so a dishonest one that got through could do anything HoardStuff can, such as reading everyone's collections. Only turn on what you want to use, and only add what you trust.

Services can name a picture on any website, such as a cover. Your browser gets it there while you choose, and your server when you add the thing.

What is in the marketplace has been checked and signed. HoardStuff looks at the signature when a package arrives, and again each time it starts. One that was changed isn't used.

## Updates

Once a day, HoardStuff asks the marketplace what is new. Types and themes are updated by themselves. Features and services wait for you: the page shows what is new, and also when a version can do more than the one you have. Choose **Update**, or **Update all**.

If a new version doesn't suit you, open the package and choose one from **Other versions**. It stays at that one until you update it.

To never ask, turn off **Look for new versions in the marketplace once a day** in Server settings. Every update of HoardStuff itself also brings the newest packages of that day.

A [test build](upkeep.md#test-builds) of HoardStuff gets the test versions of the marketplace, such as `1.0.1-dev.2612271430`, instead of its releases. Back on a release, HoardStuff no longer uses those.

## Add a package from a file

**Add from a file** takes a zip file with one package in it. That is for a type or theme that someone made, or for a server without internet: get the file from the [marketplace's releases](https://github.com/raetha/hoardstuff-marketplace/releases) on another computer.

Services and features that the marketplace didn't sign aren't accepted, because their code can read and change everything on your server. If you make one yourself, or know and trust who did, set this for the container first:

```yaml
    environment:
      HOARDSTUFF_UNSIGNED_PLUGINS: "true"
```

It can't be turned on in the browser, so that someone who gets into your account can't do it. Take it out again, and that code no longer runs. It is in your backups, and [comes back from one](upkeep.md#plugins-without-a-signature) only when you say so.

## Make one yourself

The [marketplace's repository](https://github.com/raetha/hoardstuff-marketplace#making-your-own) has guides and examples.
