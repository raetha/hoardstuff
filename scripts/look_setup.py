import json
from datetime import timedelta
from django.urls import reverse as r
from django.utils import timezone
from hoardstuff.accounts.models import User
from hoardstuff.inventory.models import Collection, CollectionType, Item, Place
from hoardstuff.lists.models import ThingList
from hoardstuff.lists import keeping
User.objects.filter(username="alex").update(is_staff=True, is_superuser=True)
alex = User.objects.get(username="alex")
own = Collection.objects.filter(owner=alex)
def of(slug): return own.filter(type__slug=slug).first()
books, films, lego = of("books"), of("dvds"), of("lego")
made = [Item.objects.create(collection=books, title=t, maker=m, series="Star Wars", added_by=alex) for t, m in (("Heir to the Empire", "Timothy Zahn"), ("Dark Force Rising", "Timothy Zahn"))]
made.append(Item.objects.create(collection=films, title="Star Wars: A New Hope", maker="George Lucas", year=1977, added_by=alex))
Item.objects.filter(pk__in=[i.pk for i in made]).update(added_at=timezone.now())
Item.objects.filter(collection=lego).update(added_at=timezone.now() - timedelta(hours=1))
mixed = ThingList.objects.create(owner=alex, name="Mixed")
keeping.put(mixed, [i.pk for i in made] + list(lego.items.values_list("pk", flat=True)[:4]))
kind = CollectionType.objects.get(slug="furniture")
rooms = Collection.objects.create(owner=alex, name="Furniture", type=kind, wall="moss")
desk = Item.objects.create(collection=rooms, title="Writing desk", maker="Lane", added_by=alex, data={"format": "Desk", "material": ["Oak", "Brass"], "size": "120 x 60 x 76 cm", "warranty": "2028-01-01"})
Item.objects.create(collection=rooms, title="Billy bookcase", maker="IKEA", added_by=alex, data={"format": "Bookcase or shelves", "model": "Billy"})
Item.objects.create(collection=rooms, title="Armchair", added_by=alex, data={"format": "Chair"})
place = Place.objects.filter(parent__isnull=False).first() or Place.objects.first()
xwing = lego.items.filter(maker="Star Wars").first()
looks = {
  "home": r("home"), "place": r("place", args=[place.pk]), "place-new": f"{r('place_new')}?in={place.pk}",
  "market": r("packages"), "market-collections": r("packages") + "?section=collections",
  "card-games": r("package", args=["card-games"]), "magic": r("package", args=["magic"]),
  "settings": r("settings"), "keywords": r("keywords"),
  "lego": r("collection", args=[lego.pk]), "theme-search": r("search") + "?maker=starwars",
  "books-series": r("collection", args=[books.pk]) + "?series=star+wars",
  "series-page": r("series", args=[books.pk]) + "?series=star+wars",
  "list-shelf": r("list", args=[mixed.pk]) + "?view=shelf", "lists": r("lists"),
  "wishes": r("wishes"), "furniture": r("collection", args=[rooms.pk]), "desk": r("item", args=[desk.pk]),
  "desk-new": r("item_new", args=[rooms.pk]), "type-page": r("collection_new"),
  "item": r("item", args=[made[0].pk]), "lego-item": r("item", args=[xwing.pk]),
  "not-found": r("item_find", args=[books.pk]) + "?q=5702010000016",
}
open("looks.json", "w").write(json.dumps(looks))
