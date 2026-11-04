import io
from dataclasses import dataclass
from pathlib import PurePath


class UnsupportedFileTypeError(ValueError):
    """Raised when a file type is not allowed or does not match its contents."""


class ParseError(ValueError):
    """Raised when a file looks valid but cannot be read."""


class EmptyDocumentError(ValueError):
    """Raised when a file contains no extractable text."""


@dataclass(frozen=True)
class ParsedSection:
    """A piece of extracted text and, for PDFs, the page it came from."""

    text: str
    page: int | None = None


# We decide the type from the file extension and the file's first bytes.
# The browser-supplied MIME type is not trusted, so we store our own.
SUPPORTED_TYPES: dict[str, str] = {
    ".pdf": "application/pdf",
    ".docx": ("application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".csv": "text/csv",
}

_TEXT_EXTENSIONS = {".txt", ".md", ".csv"}


def validate_upload(filename: str, data: bytes) -> tuple[str, str]:
    """Check an upload and return (extension, canonical MIME type)."""

    extension = PurePath(filename).suffix.lower()

    if extension not in SUPPORTED_TYPES:
        allowed = ", ".join(sorted(SUPPORTED_TYPES))
        raise UnsupportedFileTypeError(f"Unsupported file type. Allowed types: {allowed}.")

    if extension == ".pdf" and not data.startswith(b"%PDF-"):
        raise UnsupportedFileTypeError("The file is not a valid PDF.")

    if extension == ".docx" and not data.startswith(b"PK\x03\x04"):
        raise UnsupportedFileTypeError("The file is not a valid Word document.")

    if extension in _TEXT_EXTENSIONS and b"\x00" in data[:8192]:
        raise UnsupportedFileTypeError("The file is not a text file.")

    return extension, SUPPORTED_TYPES[extension]


def parse_document(filename: str, data: bytes) -> list[ParsedSection]:
    """Extract text from a supported file."""

    extension, _ = validate_upload(filename, data)

    if extension == ".pdf":
        sections = _parse_pdf(data)
    elif extension == ".docx":
        sections = _parse_docx(data)
    else:
        sections = _parse_text(data)

    sections = [
        ParsedSection(text=section.text.strip(), page=section.page)
        for section in sections
        if section.text.strip()
    ]

    if not sections:
        raise EmptyDocumentError(
            "No text could be extracted from this file. Scanned documents need OCR first."
        )

    return sections


def _parse_text(data: bytes) -> list[ParsedSection]:
    # utf-8-sig drops the invisible BOM that Windows editors add.
    return [ParsedSection(text=data.decode("utf-8-sig", errors="replace"))]


def _parse_pdf(data: bytes) -> list[ParsedSection]:
    from pypdf import PdfReader
    from pypdf.errors import PyPdfError

    try:
        reader = PdfReader(io.BytesIO(data))

        if reader.is_encrypted:
            raise ParseError("Password-protected PDFs are not supported.")

        return [
            ParsedSection(text=page.extract_text() or "", page=number)
            for number, page in enumerate(reader.pages, start=1)
        ]
    except ParseError:
        raise
    except (PyPdfError, ValueError, KeyError, OSError) as exc:
        raise ParseError("The PDF could not be read.") from exc


def _parse_docx(data: bytes) -> list[ParsedSection]:
    from docx import Document

    try:
        document = Document(io.BytesIO(data))
    except Exception as exc:
        raise ParseError("The Word document could not be read.") from exc

    lines = [paragraph.text for paragraph in document.paragraphs]

    for table in document.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells]
            lines.append(" | ".join(cells))

    return [ParsedSection(text="\n".join(lines))]
