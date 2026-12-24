"""Takes in an export, which can be far larger than any other file someone sends.

It goes straight into the data folder. Other uploads wait in /tmp, which in the container is memory and holds less
than an export with its pictures can be."""

import shutil
import tempfile

from django.core.files.uploadedfile import TemporaryUploadedFile, UploadedFile
from django.core.files.uploadhandler import StopUpload, TemporaryFileUploadHandler

from .models import folder

MOST = 4 * 1024 * 1024 * 1024
SPARE = 512 * 1024 * 1024  # bytes that stay free, since a full disk would stop everything here


class _File(TemporaryUploadedFile):
    def __init__(self, name, content_type, size, charset, content_type_extra=None):
        folder().mkdir(parents=True, exist_ok=True)
        file = tempfile.NamedTemporaryFile(prefix="coming-", dir=folder())
        UploadedFile.__init__(self, file, name, content_type, size, charset, content_type_extra)


class OnDisk(TemporaryFileUploadHandler):
    def new_file(self, *args, **kwargs):
        super(TemporaryFileUploadHandler, self).new_file(*args, **kwargs)
        self.file = _File(self.file_name, self.content_type, 0, self.charset, self.content_type_extra)

    def receive_data_chunk(self, raw_data, start):
        if start % (64 * self.chunk_size) == 0 and shutil.disk_usage(folder()).free < SPARE:
            self.file.close()
            self.request.no_room = True  # for whoever answers
            raise StopUpload(connection_reset=True)
        super().receive_data_chunk(raw_data, start)
