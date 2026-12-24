"""Short tasks that open over the page they were started from (static/popup.js).

Every one of them is a page like any other, and stays one in a new tab or without scripts. Asked for by the script,
base.html leaves out everything around it. And where the page would send someone on once it is done, the script gets
that address and what there is to say instead, so that the page behind can stay as it is."""

from django.contrib.messages import get_messages
from django.http.response import HttpResponseRedirectBase
from django.shortcuts import render


def asked(request) -> bool:
    return "X-Popup" in request.headers


def onward(response):
    """Marks a redirect that leads to the next step of a task rather than to its end."""
    response.onward = True
    return response


def says(response, template: str, context: dict):
    """What a popup's page is told by *template*, for when that is more than the message."""
    response.says = template, context
    return response


class PopupMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        # Only what a view decided: being sent to sign in isn't the end of a task.
        if not asked(request) or not getattr(request, "got_to_view", False):
            return response
        if not isinstance(response, HttpResponseRedirectBase) or getattr(response, "onward", False):
            return response
        waiting = get_messages(request)
        if request.method != "POST" and not len(waiting):
            return response
        template, context = getattr(response, "says", ("_notes.html", {}))
        done = render(request, template, context)
        list(waiting)  # said now, so not again on the next page
        done["X-Popup-Done"] = response.url
        done.cookies = response.cookies
        return done

    def process_view(self, request, *_view):
        request.got_to_view = True
