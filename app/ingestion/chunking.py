import re
from dataclasses import dataclass

from app.ingestion.parsers import ParsedSection


@dataclass(frozen=True)
class Chunk:
    """One searchable piece of a document."""

    index: int
    text: str
    page: int | None = None


# Try the biggest natural break first (paragraph), then fall back to
# smaller ones so chunks end at sentence or word boundaries when possible.
_SEPARATORS = ("\n\n", "\n", ". ", " ", "")


def _split(text: str, size: int, separators: tuple[str, ...]) -> list[str]:
    """Break text into pieces no longer than `size`.

    Each piece keeps the separator it was split on, so joining the pieces
    with "" gives back the original text.
    """

    if len(text) <= size:
        return [text]

    for position, separator in enumerate(separators):
        if separator == "":
            return [text[i : i + size] for i in range(0, len(text), size)]

        if separator not in text:
            continue

        parts = text.split(separator)
        pieces: list[str] = []

        for number, part in enumerate(parts):
            piece = part + (separator if number < len(parts) - 1 else "")

            if not piece:
                continue

            if len(piece) <= size:
                pieces.append(piece)
            else:
                pieces.extend(_split(piece, size, separators[position + 1 :]))

        return pieces

    return [text]


def chunk_text(text: str, *, chunk_size: int, overlap: int) -> list[str]:
    """Split text into overlapping chunks of at most `chunk_size` characters.

    The overlap repeats the end of one chunk at the start of the next, so a
    sentence cut at a boundary still appears whole in one of the chunks.
    """

    if chunk_size <= 0:
        raise ValueError("chunk_size must be positive.")

    if not 0 <= overlap < chunk_size:
        raise ValueError("overlap must be at least 0 and less than chunk_size.")

    text = re.sub(r"\n{3,}", "\n\n", text.replace("\r\n", "\n")).strip()

    if not text:
        return []

    chunks: list[str] = []
    window: list[str] = []
    window_length = 0

    for piece in _split(text, chunk_size, _SEPARATORS):
        if window and window_length + len(piece) > chunk_size:
            chunks.append("".join(window).strip())

            # Keep only the tail of the finished chunk as the overlap.
            while window and (window_length > overlap or window_length + len(piece) > chunk_size):
                window_length -= len(window.pop(0))

        window.append(piece)
        window_length += len(piece)

    if window:
        chunks.append("".join(window).strip())

    return [chunk for chunk in chunks if chunk]


def build_chunks(
    sections: list[ParsedSection],
    *,
    chunk_size: int,
    overlap: int,
) -> list[Chunk]:
    """Chunk every section, keeping its page number and a running index."""

    chunks: list[Chunk] = []

    for section in sections:
        for text in chunk_text(
            section.text,
            chunk_size=chunk_size,
            overlap=overlap,
        ):
            chunks.append(Chunk(index=len(chunks), text=text, page=section.page))

    return chunks
