from django.contrib import messages
from django.http import Http404
from django.shortcuts import redirect, render

from hoardstuff import siteconfig
from hoardstuff.groups.models import Group

from . import FAMILY, PERSON, SERVICES
from .models import Connection


def _families(user, **more):
    return Group.objects.filter(kind=Group.Kind.FAMILY, people__user=user, **more)


def _otherwise(service, user, holder) -> str:
    """Whose key is used when this holder has none."""
    if holder == user and FAMILY in service.levels:
        shared = Connection.objects.filter(service=service.key, family__in=_families(user)).order_by("family_id")
        if found := shared.select_related("family").first():
            return str(found.family)
    return "This server" if service.setting and siteconfig.get(service.setting) else ""


def keys(request):
    """The keys a person holds, and those of the families they manage. The server's are in Settings."""
    holders = {"me": request.user} | {
        str(family.pk): family
        for family in _families(request.user).filter(people__user=request.user, people__manager=True)
    }
    if request.method == "POST":
        holder, service = holders.get(request.POST.get("holder")), SERVICES.get(request.POST.get("service"))
        level = PERSON if holder == request.user else FAMILY
        if holder is None or service is None or level not in service.levels:
            raise Http404
        whose = {"user": holder} if level == PERSON else {"family": holder}
        secret = request.POST.get("secret", "").strip()
        if "forget" in request.POST:
            Connection.objects.filter(service=service.key, **whose).delete()
            messages.success(request, f"The {service.name} key is forgotten.")
        elif secret:
            Connection.objects.update_or_create(service=service.key, **whose, defaults={"secret": secret})
            messages.success(request, f"The {service.name} key is saved.")
        return redirect("keys")
    blocks = []
    for name, holder in holders.items():
        level = PERSON if holder == request.user else FAMILY
        whose = {"user": holder} if level == PERSON else {"family": holder}
        held = {c.service: c.secret for c in Connection.objects.filter(**whose)}
        rows = [
            {"service": s, "saved": s.key in held, "tail": held[s.key][-4:] if len(held.get(s.key, "")) > 12 else "",
             "otherwise": _otherwise(s, request.user, holder)}
            for s in SERVICES.values() if level in s.levels
        ]  # fmt: skip
        blocks.append({"key": name, "holder": holder, "mine": level == PERSON, "rows": rows})
    return render(request, "keys.html", {"blocks": blocks})
