/**
 * How an item's type reads in a result: "PDF", "Spreadsheet", "Recipe", ...
 *
 * The server sends this with every hit (`type_label`, `file_type`, `doc_type`). This
 * copy of its table (app/findling/display.py) labels items in the offline copy,
 * including ones stored before the server sent labels. tests/display_types.json
 * holds the cases both must agree on.
 */

export interface DisplayType {
  /** The file format if known, else the kind in words. */
  label: string;
  fileType: string | null;
  /** The owner's category, e.g. "Invoice". */
  docType: string | null;
}

const PDF = "PDF";
const WORD = "Word document";
const SHEET = "Spreadsheet";
const SLIDES = "Presentation";
const IMAGE = "Image";
const VIDEO = "Video";
const AUDIO = "Audio";
const TEXT = "Text";
const MARKDOWN = "Markdown note";
const EMAIL = "Email";
const ARCHIVE = "Archive";
const WEB = "Web page";

function each(label: string, names: string): [string, string][] {
  return names.split(" ").map((name) => [name, label]);
}

const EXTENSIONS = new Map<string, string>([
  ...each(PDF, "pdf"),
  ...each(WORD, "doc docx odt rtf pages"),
  ...each(SHEET, "xls xlsx ods csv tsv numbers"),
  ...each(SLIDES, "ppt pptx odp key"),
  ...each(IMAGE, "jpg jpeg png gif webp heic heif tif tiff bmp svg avif"),
  ...each(VIDEO, "mp4 mov mkv webm avi m4v"),
  ...each(AUDIO, "mp3 m4a wav flac ogg opus aac"),
  ...each(TEXT, "txt log"),
  ...each(MARKDOWN, "md markdown"),
  ...each(EMAIL, "eml msg"),
  ...each(ARCHIVE, "zip tar gz tgz 7z rar bz2 xz"),
  ...each(WEB, "html htm"),
  ...each("E-book", "epub"),
  ...each("Calendar", "ics"),
  ...each("Contact", "vcf"),
]);

const MIME_TYPES = new Map<string, string>([
  ["application/pdf", PDF],
  ["application/msword", WORD],
  ["application/rtf", WORD],
  ["application/vnd.openxmlformats-officedocument.wordprocessingml.document", WORD],
  ["application/vnd.oasis.opendocument.text", WORD],
  ["application/vnd.ms-excel", SHEET],
  ["application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", SHEET],
  ["application/vnd.oasis.opendocument.spreadsheet", SHEET],
  ["text/csv", SHEET],
  ["application/vnd.ms-powerpoint", SLIDES],
  ["application/vnd.openxmlformats-officedocument.presentationml.presentation", SLIDES],
  ["application/vnd.oasis.opendocument.presentation", SLIDES],
  ["text/plain", TEXT],
  ["text/markdown", MARKDOWN],
  ["text/html", WEB],
  ["message/rfc822", EMAIL],
  ["application/zip", ARCHIVE],
  ["application/gzip", ARCHIVE],
  ["application/x-tar", ARCHIVE],
  ["application/x-7z-compressed", ARCHIVE],
  ["application/epub+zip", "E-book"],
  ["text/calendar", "Calendar"],
  ["text/vcard", "Contact"],
]);

const MIME_FAMILIES = new Map([
  ["image", IMAGE],
  ["video", VIDEO],
  ["audio", AUDIO],
]);

/** Kinds whose title-cased name would read oddly. */
const KIND_LABELS = new Map([["todo", "To-do list"]]);

/** An identifier as words: "paperless_work" -> "Paperless work". */
export function humanize(name: string): string {
  const words = name.replace(/[_-]/g, " ").trim().split(/\s+/).join(" ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

export function kindLabel(kind: string): string {
  return KIND_LABELS.get(kind) ?? (humanize(kind) || "Item");
}

function fromMime(extra: Record<string, unknown>): string | null {
  const raw = extra.mime || extra.mime_type;
  if (typeof raw !== "string") return null;
  const mime = (raw.split(";", 1)[0] ?? "").trim().toLowerCase();
  return MIME_TYPES.get(mime) ?? MIME_FAMILIES.get(mime.split("/", 1)[0] ?? "") ?? null;
}

/** The extension the way Python's PurePosixPath.suffix finds it. */
function suffix(path: string): string {
  const name = path.trim().replace(/\/+$/, "").split("/").pop() ?? "";
  const dot = name.lastIndexOf(".");
  return dot > 0 && dot < name.length - 1 ? name.slice(dot + 1).toLowerCase() : "";
}

function fromName(extra: Record<string, unknown>, title: string): string | null {
  for (const name of [extra.filename, extra.path, title]) {
    const found = typeof name === "string" ? EXTENSIONS.get(suffix(name)) : undefined;
    if (found) return found;
  }
  return null;
}

export function displayType(
  kind: string,
  title: string,
  extra: Record<string, unknown> = {},
): DisplayType {
  const fileType = fromMime(extra) ?? fromName(extra, title);
  const docType = typeof extra.document_type === "string" ? extra.document_type.trim() : "";
  return { label: fileType ?? kindLabel(kind), fileType, docType: docType || null };
}
