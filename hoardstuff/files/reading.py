"""Which files may be kept, told by what is in them and not by their name.

Whoever opens one trusts this server, so only kinds that can't run anything are taken. Pictures are written anew,
which drops the place where a phone took them."""

import io
import re
import unicodedata
import zipfile
from dataclasses import dataclass

from django.core.files.base import ContentFile, File
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from PIL import Image, ImageOps

from hoardstuff.plugins.files import BadFile, decode

MOST_BYTES = 50 * 1024 * 1024
MOST_PIXELS = 50_000_000
LONGEST_SIDE = 60_000  # a JPEG can't be longer
MOST_LISTED = 2 * 1024 * 1024  # bytes a zip file's list of contents may take


@dataclass(frozen=True)
class Kind:
    name: str
    mime: str
    opens: bool = False  # in the browser, instead of being downloaded


KINDS = {
    "pdf": Kind("PDF", "application/pdf", opens=True),
    "jpg": Kind(gettext_lazy("Picture"), "image/jpeg", opens=True),
    "png": Kind(gettext_lazy("Picture"), "image/png", opens=True),
    "txt": Kind(gettext_lazy("Text"), "text/plain; charset=utf-8", opens=True),
    "docx": Kind("Word", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
    "xlsx": Kind("Excel", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    "odt": Kind(gettext_lazy("OpenDocument text"), "application/vnd.oasis.opendocument.text"),
    "ods": Kind(gettext_lazy("OpenDocument spreadsheet"), "application/vnd.oasis.opendocument.spreadsheet"),
}
# Named one by one, because an iPhone then turns its own kind of photo into a JPEG.
ACCEPT = "image/jpeg,image/png,image/webp,image/gif,.pdf,.txt,.docx,.xlsx,.odt,.ods"
UNKNOWN = gettext_lazy(
    "That kind of file can't be kept here. Use a PDF, a picture, or a text, Word, Excel or OpenDocument file."
)


def read(upload) -> tuple[str, File]:
    """The kind of an uploaded file and the content to keep, or BadFile."""
    if upload.size > MOST_BYTES:
        raise BadFile(_("A file can be up to %(most)s MB.") % {"most": MOST_BYTES // 1024 // 1024})
    if not upload.size:
        raise BadFile(_("That file is empty."))
    upload.seek(0)
    start = upload.read(1024)
    upload.seek(0)
    if start.lstrip().startswith(b"%PDF-"):
        return "pdf", upload
    if start.startswith(b"PK\x03\x04"):
        return _office(upload), upload
    if start.startswith((b"\xff\xd8", b"\x89PNG", b"GIF8")) or start[:4] == b"RIFF" and start[8:12] == b"WEBP":
        return _picture(upload)
    if start[4:8] == b"ftyp":
        raise BadFile(_("That kind of photo or film can't be kept here. Save the photo as a JPEG first."))
    if upload.name.lower().endswith(".txt"):
        try:
            return "txt", ContentFile(decode(upload.read()).encode())
        except (BadFile, UnicodeDecodeError) as exc:
            raise BadFile(UNKNOWN) from exc
    raise BadFile(UNKNOWN)


def _picture(upload) -> tuple[str, File]:
    out = io.BytesIO()
    try:
        with Image.open(upload, formats=["JPEG", "PNG", "WEBP", "GIF"]) as opened:
            if opened.width * opened.height > MOST_PIXELS or max(opened.size) > LONGEST_SIDE:
                raise BadFile(_("That picture is too large. Make it smaller first."))
            kind = "png" if opened.format == "PNG" else "jpg"
            upright = ImageOps.exif_transpose(opened).convert("RGB")
    except BadFile:
        raise
    except Exception as exc:  # each format's reader has errors of its own for a file that is damaged
        raise BadFile(_("This picture is damaged.")) from exc
    upright.info.clear()  # or a PNG would get what the old one said about itself
    if kind == "png":
        upright.save(out, "PNG")
    else:
        upright.save(out, "JPEG", quality=88, progressive=True)
    return kind, ContentFile(out.getvalue())


def _office(upload) -> str:
    """Word, Excel and OpenDocument files are zip files. Any other zip file could hold anything."""
    upload.seek(max(0, upload.size - 66_000))
    end = upload.read()
    found = end.rfind(b"PK\x05\x06")
    # Python reads the whole list of contents at once, however long it is.
    if found < 0 or b"PK\x06\x07" in end or int.from_bytes(end[found + 12 : found + 16], "little") > MOST_LISTED:
        raise BadFile(UNKNOWN)
    try:
        upload.seek(0)
        with zipfile.ZipFile(upload) as whole:
            names = set(whole.namelist())
            mime = b""
            if "mimetype" in names:
                with whole.open("mimetype") as inside:
                    mime = inside.read(100)
    except Exception as exc:  # as with pictures
        raise BadFile(_("This file is damaged, or locked with a password.")) from exc
    finally:
        upload.seek(0)
    if any(name.lower().endswith("vbaproject.bin") or name.startswith("Basic/") for name in names):
        raise BadFile(_("This file has macros in it, which can run on the computer of whoever opens it."))
    if "word/document.xml" in names:
        return "docx"
    if "xl/workbook.xml" in names:
        return "xlsx"
    for kind in ("odt", "ods"):
        if mime.decode("ascii", "replace").strip() == KINDS[kind].mime:
            return kind
    raise BadFile(UNKNOWN)


def title(name: str, kind: str) -> str:
    """The name a file came with, without signs that make it look like another, and ending in what it is."""
    name = "".join(letter for letter in name if unicodedata.category(letter)[0] != "C")
    name = re.sub(r'[\\/:*?"<>|]', " ", name)
    if "." in name:
        name = name.rpartition(".")[0]
    return f"{' '.join(name.split())[:110].strip(' .') or 'file'}.{kind}"
