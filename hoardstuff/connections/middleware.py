from . import asking_as


class AskerMiddleware:
    """Lets lookups made while answering someone use that person's keys."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        with asking_as(request.user):
            return self.get_response(request)
