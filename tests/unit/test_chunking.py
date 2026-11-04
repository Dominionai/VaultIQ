import re

import pytest

from app.ingestion.chunking import build_chunks, chunk_text
from app.ingestion.parsers import ParsedSection


def words(text: str) -> set[str]:
    return set(re.findall(r"\w+", text.lower()))


def test_short_text_becomes_one_chunk():
    assert chunk_text("Hello world.", chunk_size=100, overlap=10) == ["Hello world."]


def test_empty_or_blank_text_gives_no_chunks():
    assert chunk_text("", chunk_size=100, overlap=10) == []
    assert chunk_text("   \n\n  ", chunk_size=100, overlap=10) == []


def test_no_chunk_is_longer_than_the_limit():
    text = " ".join(f"word{i}" for i in range(500))

    chunks = chunk_text(text, chunk_size=120, overlap=20)

    assert len(chunks) > 1
    assert all(len(chunk) <= 120 for chunk in chunks)


def test_no_content_is_lost():
    text = "\n\n".join(f"Paragraph {i}. " + "Some sentence here. " * 12 for i in range(20))

    chunks = chunk_text(text, chunk_size=300, overlap=50)

    assert words(" ".join(chunks)) == words(text)


def test_consecutive_chunks_overlap():
    text = " ".join(f"token{i}" for i in range(300))

    chunks = chunk_text(text, chunk_size=200, overlap=60)

    for previous, current in zip(chunks, chunks[1:], strict=False):
        previous_tail = set(previous.split()[-4:])
        assert previous_tail & set(current.split()[:12])


def test_chunks_prefer_paragraph_boundaries():
    paragraph = "A" * 40
    text = f"{paragraph}\n\n{paragraph}\n\n{paragraph}"

    chunks = chunk_text(text, chunk_size=90, overlap=0)

    assert chunks == [f"{paragraph}\n\n{paragraph}", paragraph]


def test_a_single_huge_word_is_still_split():
    chunks = chunk_text("x" * 1000, chunk_size=100, overlap=0)

    assert len(chunks) == 10
    assert all(len(chunk) <= 100 for chunk in chunks)


def test_windows_line_endings_are_normalised():
    chunks = chunk_text("one\r\n\r\ntwo", chunk_size=100, overlap=0)

    assert chunks == ["one\n\ntwo"]


@pytest.mark.parametrize(
    ("size", "overlap"),
    [(0, 0), (-5, 0), (100, -1), (100, 100), (100, 150)],
)
def test_invalid_settings_are_rejected(size, overlap):
    with pytest.raises(ValueError):
        chunk_text("text", chunk_size=size, overlap=overlap)


def test_build_chunks_keeps_pages_and_numbers_chunks_in_order():
    sections = [
        ParsedSection(text="First page text. " * 30, page=1),
        ParsedSection(text="Second page text. " * 30, page=2),
    ]

    chunks = build_chunks(sections, chunk_size=200, overlap=20)

    assert [chunk.index for chunk in chunks] == list(range(len(chunks)))
    assert chunks[0].page == 1
    assert chunks[-1].page == 2
    assert {chunk.page for chunk in chunks} == {1, 2}
