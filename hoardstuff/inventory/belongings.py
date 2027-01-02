"""What else someone keeps with a thing, in tables of its own: its files, its codes, and who borrowed it. For undoing.

history.py reads the rows before and after a change, and undoing.py puts back those that differ. A change keeps them by
path, as {key: what the row says}, and only the rows that aren't alike on both sides. So undoing one loan leaves the
others alone, also the later ones."""

from datetime import date

from django.contrib.auth import get_user_model
from django.utils.translation import gettext as _
from django.utils.translation import pgettext

from hoardstuff import clock, extras
from hoardstuff.files import keeping as files
from hoardstuff.files.models import Attachment
from hoardstuff.lending import loans as lending
from hoardstuff.lending.models import BorrowRequest, Loan
from hoardstuff.together import held

from . import private
from .models import Tag


class Rows:
    """One kind of them. Keys are texts, as in JSON."""

    def read(self, numbers) -> dict[int, dict]:
        """The rows of the things with these numbers, by thing."""
        raise NotImplementedError

    def may(self, user, thing) -> bool:
        """Whether this person may know of them, and change them."""
        raise NotImplementedError

    def put_back(self, user, thing, key: str, was: dict | None) -> str:
        """Makes one row what it *was*, or takes it away. Says why not, as one of the reasons in undoing.Outcome."""
        raise NotImplementedError

    def said(self, rows: dict) -> str:
        """These rows in words, for someone who may know of them."""
        raise NotImplementedError


class Files(Rows):
    COLUMNS = ("what", "title", "shared")

    def read(self, numbers):
        found = {}
        for row in Attachment.objects.filter(item__in=numbers).values("item_id", "pk", *self.COLUMNS):
            found.setdefault(row["item_id"], {})[str(row["pk"])] = {name: row[name] for name in self.COLUMNS}
        return found

    def may(self, user, thing):
        return thing.can_change(user) and private.knows(thing, user)

    def put_back(self, user, thing, key, was):
        one = Attachment.objects.filter(pk=key, item=thing).first()
        if was is None:
            files.drop(one)
            return ""
        if one is None and not files.bring_back(thing, int(key)):
            return "file"
        Attachment.objects.filter(pk=key, item=thing).update(**was)
        return ""

    def said(self, rows):
        return "\n".join(
            f"{Attachment.What(row['what']).label}: {row['title']}"
            + (f" ({_('everyone who sees the thing sees it')})" if row["shared"] else "")
            for row in rows.values()
        )


class Tags(Rows):
    def read(self, numbers):
        found = {}
        for item, code in Tag.objects.filter(item__in=numbers).values_list("item_id", "code"):
            found.setdefault(item, {})[code] = {}
        return found

    def may(self, user, thing):
        return thing.can_change(user) and private.knows(thing, user)

    def put_back(self, user, thing, key, was):
        from . import tags

        if was is None:
            thing.tags.filter(code=key).delete()
            return ""
        try:
            tags.put_on(user, thing, key)
        except tags.BadTag:
            return "tag"
        return ""

    def said(self, rows):
        return ", ".join(rows)


class Loans(Rows):
    DAYS = ("lent_on", "due_on", "returned_on")
    COLUMNS = ("borrower_id", "name", "copies", *DAYS, "note")

    def read(self, numbers):
        found = {}
        for row in Loan.objects.filter(item__in=numbers).order_by("pk").values("item_id", "pk", *self.COLUMNS):
            said = {name: row[name] for name in self.COLUMNS if row[name] not in (None, "")}
            said |= {name: said[name].isoformat() for name in self.DAYS if name in said}
            found.setdefault(row["item_id"], {})[str(row["pk"])] = said
        return found

    def may(self, user, thing):
        return extras.is_on("loans") and private.knows(thing, user)

    def put_back(self, user, thing, key, was):
        loan = Loan.objects.filter(pk=key, item=thing).first()
        if was is None:
            loan.delete()
            return ""
        whose = was.get("borrower_id")
        if whose and not get_user_model().objects.filter(pk=whose).exists():
            return "borrower"
        loan = loan or Loan(pk=int(key), item=thing)
        for name in self.COLUMNS:
            value = was.get(name)
            if name in self.DAYS:
                value = value and date.fromisoformat(value)
            elif name in ("name", "note"):
                value = value or ""
            setattr(loan, name, value)
        try:
            lending.keep(loan)
        except lending.NotFree:
            return "lent"
        return ""

    def said(self, rows):
        people = get_user_model().objects.in_bulk({row["borrower_id"] for row in rows.values() if "borrower_id" in row})
        found = []
        for row in rows.values():
            who = people.get(row["borrower_id"]) if "borrower_id" in row else row["name"]
            parts = [str(who or _("Someone who has left"))]
            if row["copies"] > 1:
                parts.append(_("%(copies)s copies") % {"copies": row["copies"]})
            for name, text in (
                ("lent_on", pgettext("a loan", "since %(day)s")),
                ("due_on", pgettext("a loan", "back by %(day)s")),
                ("returned_on", pgettext("a loan", "came back on %(day)s")),
            ):
                if name in row:
                    parts.append(text % {"day": clock.day(row[name])})
            parts += [row["note"]] if "note" in row else []
            found.append(", ".join(parts))
        return "\n".join(found)


class Asked(Rows):
    """The answer to someone who asked to borrow it. That they ask, or no longer do, is theirs to undo by hand."""

    def read(self, numbers):
        found = {}
        for row in BorrowRequest.objects.filter(item__in=numbers).select_related(None):
            said = {"user": row.user_id, "answer": row.answer, "by": row.answered_by_id, "reply": row.reply}
            found.setdefault(row.item_id, {})[str(row.pk)] = said
        return found

    def may(self, user, thing):
        return extras.is_on("loans") and lending.is_theirs(thing, user)

    def put_back(self, user, thing, key, was):
        if was is None or not held(BorrowRequest.objects.filter(pk=key, item=thing)).first():
            return "since"
        by = get_user_model().objects.filter(pk=was["by"]).first() if was["by"] else None
        BorrowRequest.objects.filter(pk=key).update(answer=was["answer"], answered_by=by, reply=was["reply"])
        return ""

    def said(self, rows):
        people = get_user_model().objects.in_bulk({row["user"] for row in rows.values()})
        answers = {"": _("no answer yet"), "yes": _("yes"), "no": _("no")}
        return "\n".join(
            ": ".join(filter(None, (str(people.get(row["user"]) or ""), answers[row["answer"]], row["reply"])))
            for row in rows.values()
        )


KINDS: dict[str, Rows] = {"files": Files(), "tags": Tags(), "asked": Asked(), "loans": Loans()}


def off() -> set[str]:
    """Those that nobody hears of, because what they are for is turned off. Nothing changes them then."""
    return set() if extras.is_on("loans") else {"loans", "asked"}


def differ(old: dict, new: dict) -> list[dict] | None:
    """The rows of one thing that aren't the same on both sides."""
    keys = [key for key in {**old, **new} if old.get(key) != new.get(key)]
    return [{key: side[key] for key in keys if key in side} for side in (old, new)] if keys else None
