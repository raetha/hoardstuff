import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "hoardstuff.settings")
application = get_wsgi_application()

from django.http import FileResponse  # noqa: E402

from hoardstuff import jobs  # noqa: E402

# Django sends 4 kB at a time, and each time other threads get in between. A large file held up everyone for longer.
FileResponse.block_size = 256 * 1024
jobs.start()
