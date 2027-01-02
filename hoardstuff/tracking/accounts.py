"""Linking accounts at other services, and which collections stay in step with them."""

import logging
from contextlib import contextmanager
from dataclasses import asdict

from django import forms
from django.contrib import messages
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_GET, require_POST

from hoardstuff.asked import number, refused
from hoardstuff.connections.models import Connection
from hoardstuff.inventory.access import open_collection
from hoardstuff.inventory.models import ADDS, Collection
from hoardstuff.lookup import limits
from hoardstuff.plugins import Account, Plugin, ServiceError, SignInNeeded
from hoardstuff.plugins.loading import loaded
from hoardstuff.plugins.signin import Pending, begin, finish
from hoardstuff.plugins.web import Refused

from .models import Link, OutsideId, Synced, Way
from .syncing import keep_tokens, learn_folders

log = logging.getLogger(__name__)
WAITING = "linking"  # in the session


def ways(plugin: Plugin) -> list[tuple[str, str]]:
    """The kinds of sync that a service has, each with what it means."""
    found = [
        (Way.ONCE, _("Once: bring in what is there now, and then leave it")),
        (Way.IN, _("Every hour, from there to here: nothing is changed there")),
    ]
    if plugin.pushes and plugin.sends == "owned":
        found.append((Way.BOTH, _("Every hour, both ways: what you have here is also put in your collection there")))
    elif plugin.pushes:
        found.append((Way.BOTH, _("Every hour, both ways: what you change here is also changed there")))
    return found


class SyncedForm(forms.ModelForm):
    way = forms.ChoiceField(label=gettext_lazy("How to sync"), widget=forms.RadioSelect)
    field_order = ["way", "folder", "add"]

    class Meta:
        model = Synced
        fields = ["folder", "add"]
        labels = {
            "folder": gettext_lazy("Folder there"),
            "add": gettext_lazy("What to add from there"),
        }
        help_texts = {
            "folder": gettext_lazy(
                "With a folder for each collection, what you add here goes in that folder too. "
                "Moving something later on one side doesn't move it on the other."
            ),
        }

    def __init__(self, *args, plugin: Plugin, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["way"].choices = ways(plugin)
        self.initial["way"] = self.instance.way if self.instance.pk and plugin.pushes else Way.IN
        if self.instance.once:
            self.initial["way"] = Way.ONCE
        if plugin.pushes and plugin.sends in ("owned", "both"):
            self.fields["way"].help_text = _(
                "Only your own things, and those that belong to everyone you share with, are put there."
            )
        if plugin.sends == "owned":
            # It also tracks what people never had, so all of its lists would make a collection look too big.
            self.fields["add"].choices = [one for one in Synced.Add.choices if one[0] != Synced.Add.LISTS]
        if plugin.can("folders"):
            self._offer_folders()
            self.fields["add"].choices = [
                (Synced.Add.OWNED, _("What is there and not here")), (Synced.Add.NONE, Synced.Add.NONE.label)
            ]  # fmt: skip
        else:
            del self.fields["folder"]
        if not plugin.knows_owned:
            del self.fields["add"]
        elif other := _adding(self.instance):
            said = _("Now added to %(collection)s. Only one collection gets what is new.")
            if "folder" in self.fields:
                said = _("Now added to %(collection)s. Only one collection gets what is new in a folder.")
            self.fields["add"].help_text = said % {"collection": other.collection}

    def _offer_folders(self) -> None:
        known = dict(self.instance.link.connection.state.get("folders") or {})
        if self.instance.folder:
            known.setdefault(self.instance.folder, _("A folder that is gone"))
        choices = [("", _("Every folder")), *sorted(known.items(), key=lambda one: one[1].lower())]
        self.fields["folder"] = forms.ChoiceField(
            label=self.fields["folder"].label, help_text=self.fields["folder"].help_text, choices=choices,
            required=False,
        )  # fmt: skip

    def save(self, commit=True):
        way = self.cleaned_data["way"]
        self.instance.once, self.instance.send = way == Way.ONCE, way == Way.BOTH
        self.instance.done_at = None
        synced = super().save(commit)
        if synced.add != Synced.Add.NONE:
            synced.link.synced.exclude(pk=synced.pk).filter(folder=synced.folder).update(add=Synced.Add.NONE)
        return synced


def _adding(synced: Synced) -> Synced | None:
    """The other collection that gets what is new at the service, or in that folder there."""
    others = (
        synced.link.synced.exclude(pk=synced.pk).exclude(add=Synced.Add.NONE).filter(folder=synced.folder, done_at=None)
    )
    return others.select_related("collection").first()


def _pulling(kind: str = "") -> list[Plugin]:
    """The services to link, or those for one kind of collection."""
    found = [plugin for plugin in loaded().plugins.values() if plugin.pulls and (not kind or kind in plugin.kinds)]
    return sorted(found, key=lambda plugin: plugin.name.lower())


def signs(user, shelves) -> None:
    """Puts on each collection what this person syncs it with, and whether they could."""
    found = {}
    for synced in Synced.objects.filter(
        link__connection__user=user, collection__in=shelves, done_at=None
    ).select_related("link__connection"):
        if plugin := loaded().plugins.get(synced.link.connection.service):
            found.setdefault(synced.collection_id, []).append({"plugin": plugin, "stopped": synced.link.stopped})
    for shelf in shelves:
        adds = shelf.role_of(user) in ADDS
        shelf.signs = sorted(found.get(shelf.pk, []), key=lambda sign: sign["plugin"].name.lower()) if adds else []
        shelf.can_sync = adds and bool(_pulling(shelf.type.lookup))


def _plugin(key: str) -> Plugin:
    plugin = loaded().plugins.get(key)
    if not plugin or not plugin.pulls:
        raise Http404
    return plugin


def _link(user, plugin: Plugin) -> Link | None:
    found = Link.objects.filter(connection__user=user, connection__service=plugin.key)
    return found.select_related("connection__user").first()


def _fitting(user, plugin: Plugin) -> list[Collection]:
    """The collections that this person can sync with a service."""
    shelves = Collection.objects.visible_to(user).with_people().filter(type__lookup__in=plugin.kinds)
    return [shelf for shelf in shelves.order_by("name", "pk") if shelf.role_of(user) in ADDS]


def _back(shelf_pk):
    return redirect("sync", shelf_pk) if shelf_pk else redirect("linked")


def _start(link: Link) -> None:
    link.next_at = timezone.now()
    link.save(update_fields=["next_at"])


def linked(request):
    """Every service that can be linked, how the linked ones are doing, and with which collections."""
    rows = []
    for plugin in _pulling():
        link = _link(request.user, plugin)
        syncing = set(link.active.values_list("collection_id", flat=True)) if link else set()
        shelves = _fitting(request.user, plugin)
        rows.append({
            "plugin": plugin, "link": link,
            "synced": [shelf for shelf in shelves if shelf.pk in syncing],
            "others": [shelf for shelf in shelves if shelf.pk not in syncing],
        })  # fmt: skip
    return render(request, "linked.html", {"rows": rows, "waiting": request.session.get(WAITING)})


def sync(request, pk):
    """The services that one collection can stay in step with."""
    shelf = open_collection(request.user, pk, *ADDS)
    rows = []
    for plugin in _pulling(shelf.type.lookup):
        link = _link(request.user, plugin)
        synced = link and link.synced.filter(collection=shelf).first()
        form = link and SyncedForm(instance=synced or _new(link, shelf, plugin), plugin=plugin, prefix=plugin.key)
        rows.append({"plugin": plugin, "link": link, "synced": synced, "form": form, "ways": ways(plugin)})
    return render(request, "sync.html", {"shelf": shelf, "rows": rows, "waiting": request.session.get(WAITING)})


def _new(link: Link, shelf: Collection, plugin: Plugin) -> Synced:
    synced = Synced(link=link, collection=shelf)
    # One with folders is about what someone has, also when it is only told that they have it.
    if plugin.knows_owned and (plugin.sends != "owned" or plugin.can("folders")) and not _adding(synced):
        synced.add = Synced.Add.OWNED
    return synced


@contextmanager
def _answering(plugin: Plugin):
    """An answer that a plugin can't make sense of is told like any other that isn't what it should be."""
    try:
        yield
    except ServiceError:
        raise
    except Exception as exc:
        log.exception("%s failed", plugin.name)
        raise ServiceError(_("%(name)s sent something that can't be read.") % {"name": plugin.name}) from exc


def _not_let_in(plugin: Plugin) -> ServiceError:
    return ServiceError(
        _("%(name)s didn't accept that. Check what you filled in and try again.") % {"name": plugin.name}
    )


def _log_in(request, plugin: Plugin) -> str:
    """What a service gives for someone's password, which goes no further than here."""
    filled_in = [request.POST.get(name, "") for name in ("secret", "username", "password")]
    key, username, password = filled_in[0].strip(), filled_in[1].strip(), filled_in[2]
    if not (username and password):
        raise ServiceError(_("Fill in your username and your password first."))
    if not key and not plugin.has_server_key:
        raise ServiceError(_("Fill in the key, your username and your password first."))
    try:
        with _answering(plugin):
            return plugin.log_in(key, username, password)
    except Refused as exc:
        if key:
            raise _not_let_in(plugin) from exc
        raise ServiceError(
            _(
                "%(name)s didn't accept that. Check your username and password. If those are right, whoever runs this "
                "server has to check its key."
            )
            % {"name": plugin.name}
        ) from exc


def _keep(request, plugin: Plugin, shelf: Collection | None, *, secret: str = "", tokens=None) -> None:
    """Saves the way in. A key only once it is known to work. A code can't be used twice, so what came of it is
    always kept, and the page then says what is wrong."""
    account = Account(tokens.access if tokens else secret)
    name = problem = ""
    try:
        with _answering(plugin):
            name = str(plugin.check(account) or "")
    except ServiceError as exc:
        if isinstance(exc, Refused) and not tokens:  # it never let them in, so "no longer" would be wrong
            raise _not_let_in(plugin) from exc
        if not tokens:
            raise
        log.warning("%s doesn't say whose account was linked", plugin.name)
        if isinstance(exc, SignInNeeded):
            problem = str(exc)
    held, _made = Connection.objects.update_or_create(
        service=plugin.key, user=request.user, defaults={"secret": account.secret, "state": {"plugin": account.state}}
    )
    if tokens:
        keep_tokens(held, tokens)
    if not problem:
        try:
            learn_folders(held, plugin, account)
            held.save(update_fields=["state"])
        except Exception as exc:  # the first sync asks again
            log.warning("%s doesn't say which folders there are (%s)", plugin.name, type(exc).__name__)
    link, _made = Link.objects.get_or_create(connection=held)
    link.name, link.problem = name[:120], problem[:300]
    log.info("%r linked %s", request.user.get_username(), plugin.name)
    if problem:
        link.next_at = None
        link.save()
        messages.error(request, problem)
        return
    asks = shelf and not link.active.filter(collection=shelf).exists()
    link.next_at = timezone.now() if link.active.exists() else None
    link.save()
    if asks:
        messages.success(
            request, _("%(name)s is linked. Say below what should happen, and it starts.") % {"name": plugin.name}
        )
    elif link.next_at:
        messages.success(request, _("%(name)s is linked. It is synced within a minute or two.") % {"name": plugin.name})
    else:
        messages.success(request, _("%(name)s is linked. Now choose a collection to sync.") % {"name": plugin.name})


@sensitive_post_parameters("secret", "password")
@require_POST
def link(request, service):
    """Starts signing in with a code, or takes a key where a service has nothing better."""
    plugin, shelf = _plugin(service), None
    if (wanted := request.POST.get("for", "")).isdecimal():
        shelf = open_collection(request.user, number(wanted), *ADDS)
        if shelf.type.lookup not in plugin.kinds:
            raise Http404
    try:
        if plugin.signin:
            with limits.on_behalf_of(plugin):
                pending = begin(plugin.name, plugin.signin, request.build_absolute_uri(reverse("link_back")))
            request.session[WAITING] = {
                "service": plugin.key, "name": plugin.name, "shelf": shelf and shelf.pk, **asdict(pending)
            }  # fmt: skip
        elif plugin.logs_in:
            _keep(request, plugin, shelf, secret=_log_in(request, plugin))
        elif secret := request.POST.get("secret", "").strip():
            _keep(request, plugin, shelf, secret=secret)
        else:
            messages.error(request, _("Fill in the %(name)s key first.") % {"name": plugin.name})
    except ServiceError as exc:
        messages.error(request, str(exc))
    return _back(shelf and shelf.pk)


@require_POST
def link_finish(request):
    """After someone has entered the code there."""
    waiting = request.session.get(WAITING)
    if not waiting or "stop" in request.POST:
        request.session.pop(WAITING, None)
        return _back(waiting and waiting["shelf"])
    return _finish(request, waiting, request.POST.get("code", "").strip()[:200], quietly="looked" in request.POST)


@require_GET
def link_back(request):
    """Where a service sends someone who said yes or no there. Only for the sign-in this browser started, or a link
    from someone else could put their account here."""
    waiting = request.session.get(WAITING)
    refused = request.GET.get("denied", "")
    if not waiting or not _pending(waiting).is_for(refused or request.GET.get("oauth_token", "")):
        messages.error(request, _("That sign-in is no longer going on. Start again."))
        return _back(waiting and waiting["shelf"])
    if refused:
        del request.session[WAITING]
        messages.error(request, _("You said no at %(name)s, so nothing is linked.") % {"name": waiting["name"]})
        return _back(waiting["shelf"])
    return _finish(request, waiting, request.GET.get("oauth_verifier", "")[:200])


def _pending(waiting: dict) -> Pending:
    return Pending(**{key: value for key, value in waiting.items() if key not in ("service", "name", "shelf")})


def _finish(request, waiting: dict, code: str, quietly: bool = False):
    """Asks the service whether they said yes. *quietly* says nothing when they haven't yet, for a page that looks by
    itself."""
    plugin = _plugin(waiting["service"])
    # They may have lost the collection since they started.
    shelf = next((shelf for shelf in _fitting(request.user, plugin) if shelf.pk == waiting["shelf"]), None)
    try:
        if not plugin.signin:  # its key was taken out of the settings in the meantime
            raise SignInNeeded(_("That took too long. Start again for a new code."))
        with limits.on_behalf_of(plugin):
            tokens = finish(plugin.name, plugin.signin, _pending(waiting), code)
        if tokens is None:
            if not quietly:
                messages.error(
                    request, _("%(name)s hasn't heard from you yet. Say yes there first.") % {"name": plugin.name}
                )
        else:
            del request.session[WAITING]
            _keep(request, plugin, shelf, tokens=tokens)
    except SignInNeeded as exc:
        request.session.pop(WAITING, None)
        messages.error(request, str(exc))
    except ServiceError as exc:  # the code may still be good, so it stays on the page
        messages.error(request, str(exc))
    return _back(shelf and shelf.pk)


@require_POST
def sync_change(request, pk, service):
    """Sync a collection, change what happens, sync now, or stop."""
    shelf, plugin = open_collection(request.user, pk, *ADDS), _plugin(service)
    link = _link(request.user, plugin)
    if not link or shelf.type.lookup not in plugin.kinds:
        raise Http404
    synced = link.synced.filter(collection=shelf).first()
    if "stop" in request.POST:
        if synced:
            synced.delete()
            # Syncing it again starts afresh.
            _forget(request.user, plugin, item__collection=shelf)
            if not link.active.exists():
                link.next_at = None
                link.save(update_fields=["next_at"])
        messages.success(
            request,
            _("%(shelf)s no longer syncs with %(name)s. Everything stays as it is.")
            % {"shelf": shelf, "name": plugin.name},
        )
        return _back(pk)
    if "now" not in request.POST or not synced or synced.done_at:
        form = SyncedForm(request.POST, instance=synced or _new(link, shelf, plugin), plugin=plugin, prefix=plugin.key)
        if not form.is_valid():
            refused(request, form)
            return _back(pk)
        synced = form.save()
    if link.stopped:
        messages.success(request, _("Saved. Link %(name)s again to go on.") % {"name": plugin.name})
        return _back(pk)
    _start(link)
    said = _("%(shelf)s is synced within a minute or two, and every hour from then on.")
    if synced.once:
        said = _("What is there comes to %(shelf)s within a minute or two. After that, nothing syncs.")
    messages.success(request, said % {"shelf": shelf})
    return _back(pk)


@require_POST
def unlink(request, service):
    plugin = _plugin(service)
    link = _link(request.user, plugin)
    if not link:
        raise Http404
    link.connection.delete()
    log.info("%r unlinked %s", request.user.get_username(), plugin.name)
    _forget(request.user, plugin)
    messages.success(
        request, _("%(name)s is no longer linked. Everything here stays as it is.") % {"name": plugin.name}
    )
    return redirect("linked")


def _forget(user, plugin: Plugin, **which) -> None:
    """What both sides said the last time, so that linking or syncing again starts afresh."""
    OutsideId.objects.filter(user=user, service=plugin.key, **which).update(synced={})
