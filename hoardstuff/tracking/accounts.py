"""The page where someone links their accounts at other services."""

from dataclasses import asdict

from django import forms
from django.contrib import messages
from django.http import Http404
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from hoardstuff.connections.models import Connection
from hoardstuff.inventory.models import ADDS, Collection
from hoardstuff.plugins import Account, Plugin, ServiceError, SignInNeeded
from hoardstuff.plugins.loading import loaded
from hoardstuff.plugins.signin import Pending, begin, finish

from .models import Link, OutsideId
from .syncing import keep_tokens

WAITING = "linking"  # in the session


class LinkForm(forms.ModelForm):
    class Meta:
        model = Link
        fields = ["collection", "add", "send"]
        labels = {"add": "What to add from there", "collection": "Add it to", "send": "Also change things there"}
        help_texts = {"send": "What you say here about a thing, such as how far you are, then shows there too."}

    def __init__(self, *args, plugin: Plugin, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["collection"].queryset = places_for(self.instance.connection.user, plugin)
        self.fields["collection"].required = False
        if not plugin.pushes:
            del self.fields["send"]
        elif plugin.sends == "owned":
            self.fields["send"].label = "Put what I have in my collection there"
            self.fields["send"].help_text = "Only your own things, and those that belong to everyone you share with."
        if plugin.sends == "owned":
            # It also tracks what people never had, so all of its lists would make a collection look too big.
            self.fields["add"].choices = [one for one in Link.Add.choices if one[0] != Link.Add.LISTS]
        if not plugin.knows_owned:
            del self.fields["add"], self.fields["collection"]

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("add", Link.Add.NONE) != Link.Add.NONE and not cleaned.get("collection"):
            self.add_error("collection", "Choose where to add things.")
        return cleaned


def places_for(user, plugin: Plugin):
    """The collections that things from there can go into."""
    shelves = Collection.objects.visible_to(user).with_people().filter(type__lookup__in=plugin.kinds)
    fitting = [shelf.pk for shelf in shelves if shelf.role_of(user) in ADDS]
    return Collection.objects.filter(pk__in=fitting)


def _plugin(key: str) -> Plugin:
    plugin = loaded().plugins.get(key)
    if not plugin or not plugin.pulls:
        raise Http404
    return plugin


def _link(user, plugin: Plugin) -> Link | None:
    found = Link.objects.filter(connection__user=user, connection__service=plugin.key)
    return found.select_related("connection__user").first()


def linked(request):
    """Every service that can be linked, and how the linked ones are doing."""
    rows = []
    for plugin in sorted(
        (p for p in loaded().plugins.values() if p.pulls and not p.needs_app), key=lambda p: p.name.lower()
    ):
        link = _link(request.user, plugin)
        form = LinkForm(instance=link, plugin=plugin, prefix=plugin.key) if link else None
        rows.append(
            {"plugin": plugin, "link": link, "form": form, "stopped": link and link.problem and not link.next_at}
        )
    waiting = request.session.get(WAITING)
    return render(request, "linked.html", {"rows": rows, "waiting": waiting})


def _keep(request, plugin: Plugin, *, secret: str = "", tokens=None) -> None:
    """Saves the way in once it is known to work."""
    account = Account(tokens.access if tokens else secret)
    name = plugin.check(account)
    held, _ = Connection.objects.update_or_create(
        service=plugin.key, user=request.user, defaults={"secret": account.secret, "state": {"plugin": account.state}}
    )
    if tokens:
        keep_tokens(held, tokens)
    link, new = Link.objects.get_or_create(connection=held)
    link.name, link.problem = str(name)[:120], ""
    if new:
        link.collection = places_for(request.user, plugin).first()
        if plugin.sends == "owned" or not plugin.knows_owned:
            link.add = Link.Add.NONE
        if LinkForm(instance=link, plugin=plugin).fields:
            messages.success(request, f"{plugin.name} is linked. Say below what should happen, and it starts.")
        else:  # nothing to ask
            link.next_at = timezone.now()
            messages.success(request, f"{plugin.name} is linked. The first sync starts within a minute or two.")
    else:
        link.next_at = timezone.now()
        messages.success(request, f"{plugin.name} is linked again.")
    link.save()


@require_POST
def link(request, service):
    """Starts signing in with a code, or takes a key where a service has nothing better."""
    plugin = _plugin(service)
    try:
        if plugin.signin:
            pending = begin(plugin.name, plugin.signin)
            request.session[WAITING] = {"service": plugin.key, "name": plugin.name, **asdict(pending)}
        elif secret := request.POST.get("secret", "").strip():
            _keep(request, plugin, secret=secret)
    except ServiceError as exc:
        messages.error(request, str(exc))
    return redirect("linked")


@require_POST
def link_finish(request):
    """After someone has entered the code there."""
    waiting = request.session.get(WAITING)
    if not waiting or "stop" in request.POST:
        request.session.pop(WAITING, None)
        return redirect("linked")
    plugin = _plugin(waiting["service"])
    pending = Pending(**{key: value for key, value in waiting.items() if key not in ("service", "name")})
    try:
        tokens = finish(plugin.name, plugin.signin, pending)
        if tokens is None:
            messages.error(request, f"{plugin.name} hasn't heard from you yet. Enter the code there first.")
            return redirect("linked")
        del request.session[WAITING]
        _keep(request, plugin, tokens=tokens)
    except SignInNeeded as exc:
        request.session.pop(WAITING, None)
        messages.error(request, str(exc))
    except ServiceError as exc:  # the code may still be good, so it stays on the page
        messages.error(request, str(exc))
    return redirect("linked")


@require_POST
def link_change(request, service):
    """What should happen, sync now, or unlink."""
    plugin = _plugin(service)
    link = _link(request.user, plugin)
    if not link:
        raise Http404
    if "unlink" in request.POST:
        link.connection.delete()
        # Linking it again starts afresh.
        OutsideId.objects.filter(user=request.user, service=plugin.key).update(synced={})
        messages.success(request, f"{plugin.name} is no longer linked. Everything here stays as it is.")
        return redirect("linked")
    if "now" not in request.POST:
        form = LinkForm(request.POST, instance=link, plugin=plugin, prefix=plugin.key)
        if not form.is_valid():
            messages.error(request, " ".join(text for errors in form.errors.values() for text in errors))
            return redirect("linked")
        form.save()
    link.next_at = timezone.now()
    link.save(update_fields=["next_at"])
    messages.success(request, f"{plugin.name} is synced within a minute or two, and every hour from then on.")
    return redirect("linked")
