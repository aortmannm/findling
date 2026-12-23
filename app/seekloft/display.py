"""How an item's type reads in a result: "PDF", "Spreadsheet", "Recipe", ...

Derived when results leave the API, from what the index already stores (``kind``,
``title`` and ``extra``), so a better label never needs a re-sync. Connectors help
by putting any of these generic keys into ``Item.extra``:

- ``mime`` (or ``mime_type``): the file's media type, e.g. ``application/pdf``
- ``filename`` or ``path``: the file name, whose extension names the format
- ``document_type``: a category the owner gave the item, e.g. "Invoice"

The web app mirrors this table in ``web/src/lib/displayType.ts`` for items in the
offline copy; ``tests/display_types.json`` holds the cases both must agree on.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import PurePosixPath

PDF = "PDF"
WORD = "Word document"
SHEET = "Spreadsheet"
SLIDES = "Presentation"
IMAGE = "Image"
VIDEO = "Video"
AUDIO = "Audio"
TEXT = "Text"
MARKDOWN = "Markdown note"
EMAIL = "Email"
ARCHIVE = "Archive"
WEB = "Web page"
EBOOK = "E-book"
CALENDAR = "Calendar"
CONTACT = "Contact"

_EXTENSIONS: dict[str, str] = {
    "pdf": PDF,
    **dict.fromkeys(("doc", "docx", "odt", "rtf", "pages"), WORD),
    **dict.fromkeys(("xls", "xlsx", "ods", "csv", "tsv", "numbers"), SHEET),
    **dict.fromkeys(("ppt", "pptx", "odp", "key"), SLIDES),
    **dict.fromkeys(
        ("jpg", "jpeg", "png", "gif", "webp", "heic", "heif", "tif", "tiff", "bmp", "svg", "avif"),
        IMAGE,
    ),
    **dict.fromkeys(("mp4", "mov", "mkv", "webm", "avi", "m4v"), VIDEO),
    **dict.fromkeys(("mp3", "m4a", "wav", "flac", "ogg", "opus", "aac"), AUDIO),
    **dict.fromkeys(("txt", "log"), TEXT),
    **dict.fromkeys(("md", "markdown"), MARKDOWN),
    **dict.fromkeys(("eml", "msg"), EMAIL),
    **dict.fromkeys(("zip", "tar", "gz", "tgz", "7z", "rar", "bz2", "xz"), ARCHIVE),
    **dict.fromkeys(("html", "htm"), WEB),
    "epub": EBOOK,
    "ics": CALENDAR,
    "vcf": CONTACT,
}

_MIME_TYPES: dict[str, str] = {
    "application/pdf": PDF,
    "application/msword": WORD,
    "application/rtf": WORD,
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": WORD,
    "application/vnd.oasis.opendocument.text": WORD,
    "application/vnd.ms-excel": SHEET,
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": SHEET,
    "application/vnd.oasis.opendocument.spreadsheet": SHEET,
    "text/csv": SHEET,
    "application/vnd.ms-powerpoint": SLIDES,
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": SLIDES,
    "application/vnd.oasis.opendocument.presentation": SLIDES,
    "text/plain": TEXT,
    "text/markdown": MARKDOWN,
    "text/html": WEB,
    "message/rfc822": EMAIL,
    "application/zip": ARCHIVE,
    "application/gzip": ARCHIVE,
    "application/x-tar": ARCHIVE,
    "application/x-7z-compressed": ARCHIVE,
    "application/epub+zip": EBOOK,
    "text/calendar": CALENDAR,
    "text/vcard": CONTACT,
}

_MIME_FAMILIES = {"image": IMAGE, "video": VIDEO, "audio": AUDIO}

#: Kinds whose title-cased name would read oddly.
_KIND_LABELS = {"todo": "To-do list"}


@dataclass(frozen=True, slots=True)
class DisplayType:
    #: What the result shows: the file format if known, else the kind ("Recipe").
    label: str
    #: The file format, if the item is a file and the format is known.
    file_type: str | None
    #: The owner's own category for the item ("Invoice"), if the source has one.
    doc_type: str | None


def display_type(kind: str, title: str, extra: Mapping[str, object]) -> DisplayType:
    file_type = _from_mime(extra) or _from_name(extra, title)
    doc_type = extra.get("document_type")
    if not isinstance(doc_type, str):
        doc_type = ""
    return DisplayType(
        label=file_type or kind_label(kind),
        file_type=file_type,
        doc_type=doc_type.strip() or None,
    )


def kind_label(kind: str) -> str:
    """A connector's own ``kind`` as words: "smart_list" -> "Smart list"."""
    return _KIND_LABELS.get(kind) or humanize(kind) or "Item"


def source_label(name: str, type_name: str, title: str) -> str:
    """A source as people read it: the service's title ("Home Assistant") when the
    source kept its type's name, else the configured name in words ("Paperless work")."""
    return (title or humanize(name)) if name == type_name else humanize(name)


def humanize(name: str) -> str:
    """An identifier as words: "paperless_work" -> "Paperless work"."""
    words = " ".join(name.replace("_", " ").replace("-", " ").split())
    return words[:1].upper() + words[1:]


def _from_mime(extra: Mapping[str, object]) -> str | None:
    mime = extra.get("mime") or extra.get("mime_type")
    if not isinstance(mime, str):
        return None
    mime = mime.split(";", 1)[0].strip().lower()
    return _MIME_TYPES.get(mime) or _MIME_FAMILIES.get(mime.split("/", 1)[0])


def _from_name(extra: Mapping[str, object], title: str) -> str | None:
    for name in (extra.get("filename"), extra.get("path"), title):
        suffix = PurePosixPath(name.strip()).suffix if isinstance(name, str) else ""
        if found := _EXTENSIONS.get(suffix[1:].lower()):
            return found
    return None
