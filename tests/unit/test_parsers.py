import pytest

from app.ingestion.parsers import (
    EmptyDocumentError,
    ParseError,
    UnsupportedFileTypeError,
    parse_document,
    validate_upload,
)


def test_text_file_is_parsed():
    sections = parse_document("policy.txt", b"Leave policy: 20 days.")

    assert [section.text for section in sections] == ["Leave policy: 20 days."]
    assert sections[0].page is None


def test_markdown_and_csv_are_parsed():
    assert parse_document("notes.md", b"# Title\n\nBody")[0].text.startswith("# Title")
    assert "region,revenue" in parse_document("data.csv", b"region,revenue\nEU,10")[0].text


def test_utf8_bom_is_removed():
    sections = parse_document("a.txt", "﻿Hello".encode())

    assert sections[0].text == "Hello"


def test_pdf_pages_are_extracted_with_page_numbers(make_pdf):
    data = make_pdf(["Quarterly revenue grew", "Operating costs fell"])

    sections = parse_document("report.pdf", data)

    assert [section.page for section in sections] == [1, 2]
    assert "Quarterly revenue grew" in sections[0].text
    assert "Operating costs fell" in sections[1].text


def test_docx_paragraphs_and_tables_are_extracted(make_docx):
    data = make_docx(
        ["Travel policy"],
        table=[["Level", "Daily limit"], ["Manager", "150 USD"]],
    )

    sections = parse_document("travel.docx", data)

    assert "Travel policy" in sections[0].text
    assert "Manager | 150 USD" in sections[0].text


def test_blank_file_is_rejected_as_empty():
    with pytest.raises(EmptyDocumentError):
        parse_document("blank.txt", b"   \n  ")


def test_pdf_without_text_is_rejected_as_empty(make_pdf):
    with pytest.raises(EmptyDocumentError):
        parse_document("scan.pdf", make_pdf([""]))


def test_unknown_extension_is_rejected():
    with pytest.raises(UnsupportedFileTypeError):
        validate_upload("malware.exe", b"MZ....")


def test_file_without_extension_is_rejected():
    with pytest.raises(UnsupportedFileTypeError):
        validate_upload("README", b"hello")


def test_extension_must_match_contents():
    # A renamed file: .pdf extension but not a PDF.
    with pytest.raises(UnsupportedFileTypeError):
        validate_upload("fake.pdf", b"<html>not a pdf</html>")

    with pytest.raises(UnsupportedFileTypeError):
        validate_upload("fake.docx", b"plain text")


def test_binary_data_is_not_accepted_as_text():
    with pytest.raises(UnsupportedFileTypeError):
        validate_upload("fake.txt", b"abc\x00\x01\x02binary")


def test_corrupt_pdf_gives_a_clean_error():
    with pytest.raises(ParseError):
        parse_document("broken.pdf", b"%PDF-1.4\nthis is not really a pdf")


def test_corrupt_docx_gives_a_clean_error():
    with pytest.raises(ParseError):
        parse_document("broken.docx", b"PK\x03\x04garbage")


def test_canonical_mime_type_is_chosen_by_the_server():
    assert validate_upload("a.pdf", b"%PDF-1.4")[1] == "application/pdf"
    assert validate_upload("a.md", b"# hi")[1] == "text/markdown"
