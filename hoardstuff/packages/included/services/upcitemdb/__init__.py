from hoardstuff.plugins import (
    Candidate,
    Plugin,
    fetch,
    read_json,
)
from hoardstuff.plugins import gettext_lazy as _


class UpcItemDb(Plugin):
    """What a shop would call the thing with this barcode. 100 requests a day without an account."""

    key, name, kinds = "upcitemdb", "UPCitemdb", ()
    about = _("What shops call the thing with a barcode.")
    rank = 50

    @classmethod
    def in_shops(cls, barcode: str) -> list[Candidate]:
        body = fetch(cls.name, "https://api.upcitemdb.com/prod/trial/lookup", {"upc": barcode}, pace=1)
        found = []
        for item in read_json(cls.name, body).get("items", [])[:1]:
            pictures = [u for u in item.get("images") or [] if u.startswith("https://")]
            found.append(
                Candidate(
                    title=item.get("title", ""),
                    maker=item.get("brand") or "",
                    identifier=barcode,
                    amazon=item.get("asin") or "",
                    data={"summary": item.get("description") or "", "category": item.get("category") or ""},
                    cover_url=pictures[0] if pictures else "",
                    source=cls.key,
                    source_id=item.get("ean") or barcode,
                    source_url=f"https://www.upcitemdb.com/upc/{barcode}",
                    exact=True,
                )
            )
        return found
