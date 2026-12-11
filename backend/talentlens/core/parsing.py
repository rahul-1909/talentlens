"""File security gate and text extraction.

Every upload is treated as hostile: type is decided by magic bytes (not the extension),
size is capped, and ZIP archives are checked for zip bombs and path tricks before any
member is read.
"""

from __future__ import annotations

import hashlib
import io
import unicodedata
import zipfile
from dataclasses import dataclass, field

from talentlens.config import Settings, get_settings


class FileRejected(ValueError):
    """Raised when a file fails the security gate. The message is safe to show users."""


@dataclass(frozen=True)
class Document:
    name: str
    text: str
    content_hash: str
    raw: bytes = field(default=b"", repr=False, compare=False)  # original bytes, for storage


_PDF = b"%PDF-"
_ZIP = b"PK\x03\x04"


def sniff(data: bytes) -> str:
    if data.startswith(_PDF):
        return "pdf"
    if data.startswith(_ZIP):
        # DOCX is a ZIP containing word/document.xml
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as zf:
                if "word/document.xml" in zf.namelist():
                    return "docx"
        except zipfile.BadZipFile:
            return "unknown"
        return "zip"
    try:
        data[:4096].decode("utf-8")
    except UnicodeDecodeError:
        return "unknown"
    return "txt"


def content_hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def normalize_text(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    lines = [" ".join(line.split()) for line in text.splitlines()]
    out: list[str] = []
    for line in lines:
        if line or (out and out[-1]):
            out.append(line)
    return "\n".join(out).strip()


def _pdf_text(data: bytes) -> str:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted:
        raise FileRejected("Encrypted PDFs are not supported")
    return "\n".join(page.extract_text() or "" for page in reader.pages)


def _docx_text(data: bytes) -> str:
    import docx

    d = docx.Document(io.BytesIO(data))
    parts = [p.text for p in d.paragraphs]
    for table in d.tables:
        for row in table.rows:
            parts.append(" | ".join(cell.text for cell in row.cells))
    return "\n".join(parts)


def extract_document(name: str, data: bytes, settings: Settings | None = None) -> Document:
    s = settings or get_settings()
    if len(data) > s.max_file_bytes:
        raise FileRejected(f"{name}: file larger than {s.max_file_bytes // 1024 // 1024} MB")
    kind = sniff(data)
    try:
        if kind == "pdf":
            raw = _pdf_text(data)
        elif kind == "docx":
            raw = _docx_text(data)
        elif kind == "txt":
            raw = data.decode("utf-8", errors="replace")
        else:
            raise FileRejected(f"{name}: unsupported file type ({kind})")
    except FileRejected:
        raise
    except Exception as exc:  # malformed files must not crash the batch
        raise FileRejected(f"{name}: could not be parsed") from exc

    text = normalize_text(raw)[: s.max_text_chars]
    if not text:
        raise FileRejected(f"{name}: no extractable text (scanned image? OCR not enabled)")
    return Document(name=name, text=text, content_hash=content_hash(data), raw=data)


def expand_upload(
    name: str, data: bytes, settings: Settings | None = None
) -> tuple[list[Document], list[str]]:
    """Expand an upload (one file or a ZIP of resumes) into parsed documents.

    Returns (documents, errors). One bad file never fails the whole batch.
    """
    s = settings or get_settings()
    if sniff(data) != "zip":
        try:
            return [extract_document(name, data, s)], []
        except FileRejected as exc:
            return [], [str(exc)]

    if len(data) > s.max_zip_uncompressed_bytes:
        return [], [f"{name}: archive too large"]
    docs: list[Document] = []
    errors: list[str] = []
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        members = [m for m in zf.infolist() if not m.is_dir()]
        if len(members) > s.max_zip_files:
            return [], [f"{name}: more than {s.max_zip_files} files in archive"]
        total = sum(m.file_size for m in members)
        compressed = max(1, sum(m.compress_size for m in members))
        if total > s.max_zip_uncompressed_bytes or total / compressed > s.max_zip_ratio:
            return [], [f"{name}: archive rejected (possible zip bomb)"]
        for m in members:
            base = m.filename.replace("\\", "/").rsplit("/", 1)[-1]
            if base.startswith(".") or m.filename.startswith("__MACOSX"):
                continue
            if m.file_size > s.max_file_bytes:
                errors.append(f"{base}: file too large")
                continue
            member = zf.read(m)
            if sniff(member) == "zip":
                errors.append(f"{base}: nested archives are not allowed")
                continue
            try:
                docs.append(extract_document(base, member, s))
            except FileRejected as exc:
                errors.append(str(exc))
    return docs, errors
