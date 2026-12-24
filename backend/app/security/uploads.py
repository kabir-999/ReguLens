"""Upload validation and safe storage.

* Size limits enforced while reading.
* Type determined from content (magic bytes + parser validation), never the extension alone.
* PDFs are opened with PyMuPDF to ensure they parse; encrypted PDFs rejected; active content
  (JavaScript, launch actions, embedded files) is detected and either rejected or flagged.
* Files are stored under server-generated names in a fixed directory (no user-controlled paths).
"""

from __future__ import annotations

import hashlib
import re
import uuid
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf as fitz

from app.core.config import get_settings


class UploadRejectedError(ValueError):
    pass


@dataclass
class ValidatedFile:
    content: bytes
    mime_type: str
    sha256: str
    safe_name: str
    page_count: int | None = None
    flags: list[str] = field(default_factory=list)


_ACTIVE_PDF_PATTERNS = {
    "javascript": re.compile(rb"/(JavaScript|JS)\b"),
    "launch_action": re.compile(rb"/Launch\b"),
    "open_action": re.compile(rb"/OpenAction\b"),
    "embedded_file": re.compile(rb"/EmbeddedFile\b"),
    "xfa_form": re.compile(rb"/XFA\b"),
    "rich_media": re.compile(rb"/RichMedia\b"),
}
_REJECT_FLAGS = {"javascript", "launch_action", "embedded_file", "rich_media"}

EVIDENCE_TYPES = {"application/pdf", "image/png", "image/jpeg", "text/plain", "text/csv"}


def sanitize_filename(name: str | None, default: str = "document") -> str:
    name = (name or default).replace("\\", "/").split("/")[-1]
    name = re.sub(r"[^A-Za-z0-9._ \-()]", "_", name).strip(" .")
    return (name or default)[:200]


def sniff_mime(content: bytes) -> str | None:
    if content.startswith(b"%PDF-"):
        return "application/pdf"
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if content.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    head = content[:65536]
    # Reject binary content: control bytes other than tab/LF/CR (this also catches ELF, Mach-O, etc.).
    if any((b < 0x20 and b not in (0x09, 0x0A, 0x0D)) or b == 0x7F for b in head):
        return None
    try:
        head.decode("utf-8")
    except UnicodeDecodeError as exc:
        if exc.start < len(head) - 4:  # tolerate a multi-byte char cut at the sample boundary
            return None
    return "text/plain"


def inspect_pdf(content: bytes, max_pages: int) -> tuple[int, list[str]]:
    flags = [name for name, pat in _ACTIVE_PDF_PATTERNS.items() if pat.search(content)]
    try:
        doc = fitz.open(stream=content, filetype="pdf")
    except Exception as exc:
        raise UploadRejectedError("File is not a valid PDF") from exc
    try:
        if doc.needs_pass or doc.is_encrypted:
            raise UploadRejectedError("Encrypted or password-protected PDFs are not accepted")
        if doc.page_count == 0:
            raise UploadRejectedError("PDF has no pages")
        if doc.page_count > max_pages:
            raise UploadRejectedError(f"PDF exceeds the {max_pages}-page limit")
        if doc.embfile_count() > 0 and "embedded_file" not in flags:
            flags.append("embedded_file")
        return doc.page_count, flags
    finally:
        doc.close()


def validate_pdf_upload(content: bytes, filename: str | None) -> ValidatedFile:
    settings = get_settings()
    if not content:
        raise UploadRejectedError("Empty file")
    if len(content) > settings.max_upload_bytes:
        raise UploadRejectedError("File exceeds the maximum upload size")
    if sniff_mime(content) != "application/pdf":
        raise UploadRejectedError("Only PDF documents are accepted (content check failed)")
    pages, flags = inspect_pdf(content, settings.max_pdf_pages)
    dangerous = sorted(set(flags) & _REJECT_FLAGS)
    if dangerous:
        raise UploadRejectedError(f"PDF contains active content that is not allowed: {', '.join(dangerous)}")
    return ValidatedFile(content, "application/pdf", hashlib.sha256(content).hexdigest(),
                         sanitize_filename(filename, "document.pdf"), pages, flags)


def validate_evidence_upload(content: bytes, filename: str | None) -> ValidatedFile:
    settings = get_settings()
    if not content:
        raise UploadRejectedError("Empty file")
    if len(content) > settings.max_upload_bytes:
        raise UploadRejectedError("File exceeds the maximum upload size")
    mime = sniff_mime(content)
    safe = sanitize_filename(filename, "evidence")
    if mime == "text/plain" and safe.lower().endswith(".csv"):
        mime = "text/csv"
    if mime not in EVIDENCE_TYPES:
        raise UploadRejectedError("Unsupported evidence type. Allowed: PDF, PNG, JPEG, TXT, CSV")
    pages, flags = (None, [])
    if mime == "application/pdf":
        pages, flags = inspect_pdf(content, settings.max_pdf_pages)
        if set(flags) & _REJECT_FLAGS:
            raise UploadRejectedError("PDF contains active content that is not allowed")
    return ValidatedFile(content, mime, hashlib.sha256(content).hexdigest(), safe, pages, flags)


def store_file(content: bytes, category: str, extension: str) -> str:
    """Store bytes under a random name. Returns a storage-relative path."""
    if category not in {"documents", "evidence", "reports"}:
        raise ValueError("invalid storage category")
    if not re.fullmatch(r"\.[a-z0-9]{1,5}", extension):
        raise ValueError("invalid extension")
    base = get_settings().storage_dir.resolve()
    rel = Path(category) / uuid.uuid4().hex[:2] / f"{uuid.uuid4().hex}{extension}"
    dest = base / rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(content)
    return str(rel)


def resolve_storage_path(rel: str) -> Path:
    """Resolve a stored relative path, refusing anything outside the storage root."""
    base = get_settings().storage_dir.resolve()
    path = (base / rel).resolve()
    if not path.is_relative_to(base):
        raise PermissionError("Path traversal attempt blocked")
    return path


EXTENSION_FOR = {"application/pdf": ".pdf", "image/png": ".png", "image/jpeg": ".jpg",
                 "text/plain": ".txt", "text/csv": ".csv"}
