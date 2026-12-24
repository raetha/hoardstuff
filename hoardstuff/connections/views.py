from django.contrib import messages
from django.http import Http404
from django.shortcuts import redirect, render
from django.utils.translation import gettext as _

from hoardstuff.groups.models import Group
from hoardstuff.inventory import values

from . import FAMILY, PERSON, SERVER, of_server, services, sources
from .models import Connection


def _families(user, **more):
    return Group.objects.filter(kind=Group.Kind.FAMILY, people__user=user, **more)


def _otherwise(service, user, holder) -> str:
    """Whose key is used when this holder has none."""
    if holder == user and FAMILY in service.levels:
        shared = Connection.objects.filter(service=service.key, family__in=_families(user)).order_by("family_id")
        if found := shared.select_related("family").first():
            return str(found.family)
    return _("This server") if SERVER in service.levels and of_server(service.key)[1] else ""


def _save_login(request, service, whose, given, secret) -> None:
    """Keeps an id and its secret. An empty box leaves what is saved, but one is no use without the other."""
    kept = Connection.objects.filter(service=service.key, **whose).first() or Connection(service=service.key, **whose)
    kept.settings = {**kept.settings, "id": given or kept.settings.get("id", "")}
    kept.secret = secret or kept.secret
    if not (kept.settings["id"] and kept.secret):
        messages.error(request, _("%(name)s needs both the client ID and the client secret.") % {"name": service.name})
    elif given or secret:
        kept.save()
        messages.success(request, _("The %(name)s key is saved.") % {"name": service.name})
    else:
        messages.info(request, _("The boxes were empty, so nothing was changed."))


def _boxes(user, holders: dict) -> dict[str, list[dict]]:
    """For each service, a box for the key of each holder that may have one."""
    found = {service.key: [] for service in services().values()}
    for name, holder in holders.items():
        level = PERSON if holder == user else FAMILY
        saved = {c.service: c for c in Connection.objects.filter(**{"user" if level == PERSON else "family": holder})}
        for service in services().values():
            if level not in service.levels:
                continue
            kept = saved.get(service.key)
            found[service.key].append({
                "holder": holder, "key": name, "mine": level == PERSON, "service": service, "saved": kept is not None,
                "tail": kept.secret[-4:] if kept and len(kept.secret) > 12 else "",
                "id": kept.settings.get("id", "") if kept else "", "otherwise": _otherwise(service, user, holder),
            })  # fmt: skip
    return found


def keys(request):
    """The keys a person holds, and those of the families they manage. The server's are in Settings."""
    holders = {"me": request.user} | {
        str(family.pk): family
        for family in _families(request.user).filter(people__user=request.user, people__manager=True)
    }
    if request.method == "POST":
        holder, service = holders.get(request.POST.get("holder")), services().get(request.POST.get("service"))
        level = PERSON if holder == request.user else FAMILY
        if holder is None or service is None or level not in service.levels:
            raise Http404
        whose = {"user": holder} if level == PERSON else {"family": holder}
        secret = request.POST.get("secret", "").strip()
        if "forget" in request.POST:
            Connection.objects.filter(service=service.key, **whose).delete()
            messages.success(request, _("The %(name)s key is forgotten.") % {"name": service.name})
        elif service.has_id:
            _save_login(request, service, whose, request.POST.get("id", "").strip(), secret)
        elif secret:
            Connection.objects.update_or_create(service=service.key, **whose, defaults={"secret": secret})
            messages.success(request, _("The %(name)s key is saved.") % {"name": service.name})
        else:
            messages.error(request, _("Fill in the %(name)s key first.") % {"name": service.name})
        values.key_changed(service.key, holder if level == PERSON else None)
        return redirect(f"{request.get_full_path()}#{service.key}")
    kind, kinds = sources.choices(request.GET.get("type", ""))
    boxes = _boxes(request.user, holders)
    parts = [
        (name, [{"source": source, "boxes": boxes.get(source.plugin.key, [])} for source in found])
        for name, found in sources.sections(kind)
    ]
    families = [holder for holder in holders.values() if holder != request.user]
    return render(request, "keys.html", {"parts": parts, "kind": kind, "kinds": kinds, "families": families})
