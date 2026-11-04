import pytest

from app.vectorstore.base import ChunkRecord
from app.vectorstore.embeddings import HashEmbedder


@pytest.fixture
def embedder():
    return HashEmbedder(dimension=256)


def record(document_id, category, text, index=0, page=None):
    return ChunkRecord(
        document_id=document_id,
        category=category,
        title=f"Doc {document_id}",
        filename=f"doc{document_id}.txt",
        chunk_index=index,
        page=page,
        text=text,
    )


def index(vector_store, embedder, records):
    vector_store.ensure_collection(embedder.dimension)
    vectors = embedder.embed_documents([r.text for r in records])
    vector_store.upsert_chunks(records, vectors)


def search(vector_store, embedder, query, categories, limit=10, min_score=0.0):
    return vector_store.search(
        embedder.embed_query(query),
        categories=categories,
        limit=limit,
        min_score=min_score,
    )


def test_search_returns_the_most_relevant_chunk_first(vector_store, embedder):
    index(
        vector_store,
        embedder,
        [
            record(1, "general", "Office hours are nine to five on weekdays."),
            record(2, "general", "Parental leave lasts ninety days for new parents."),
        ],
    )

    hits = search(vector_store, embedder, "how long is parental leave", ["general"])

    assert hits[0].document_id == 2
    assert hits[0].score >= hits[-1].score


def test_search_only_returns_allowed_categories(vector_store, embedder):
    index(
        vector_store,
        embedder,
        [
            record(1, "general", "Salary bands are reviewed every year."),
            record(2, "hr", "Salary bands for engineers range widely."),
            record(3, "finance", "Salary budget for the next quarter."),
        ],
    )

    hits = search(vector_store, embedder, "salary bands", ["general"])

    assert {hit.category for hit in hits} == {"general"}
    assert {hit.document_id for hit in hits} == {1}


def test_search_with_several_allowed_categories(vector_store, embedder):
    index(
        vector_store,
        embedder,
        [
            record(1, "general", "Quarterly planning overview."),
            record(2, "finance", "Quarterly planning budget."),
            record(3, "hr", "Quarterly planning headcount."),
        ],
    )

    hits = search(vector_store, embedder, "quarterly planning", ["general", "finance"])

    assert {hit.category for hit in hits} == {"general", "finance"}


def test_empty_category_list_returns_nothing_instead_of_everything(vector_store, embedder):
    index(vector_store, embedder, [record(1, "general", "Anything at all.")])

    assert search(vector_store, embedder, "anything", []) == []


def test_unknown_category_matches_nothing(vector_store, embedder):
    index(vector_store, embedder, [record(1, "general", "Anything at all.")])

    assert search(vector_store, embedder, "anything", ["no-such-category"]) == []


def test_min_score_drops_weak_matches(vector_store, embedder):
    index(
        vector_store,
        embedder,
        [
            record(1, "general", "Parental leave policy details."),
            record(2, "general", "Server cooling maintenance."),
        ],
    )

    hits = search(vector_store, embedder, "parental leave", ["general"], min_score=0.5)

    assert [hit.document_id for hit in hits] == [1]


def test_limit_is_respected(vector_store, embedder):
    index(
        vector_store,
        embedder,
        [record(1, "general", f"Expense policy section {i}.", index=i) for i in range(6)],
    )

    assert len(search(vector_store, embedder, "expense policy", ["general"], limit=3)) == 3


def test_hit_carries_citation_details(vector_store, embedder):
    index(
        vector_store,
        embedder,
        [
            record(7, "finance", "Net revenue rose in the third quarter.", index=4, page=12),
        ],
    )

    hit = search(vector_store, embedder, "net revenue", ["finance"])[0]

    assert (hit.document_id, hit.title, hit.filename) == (7, "Doc 7", "doc7.txt")
    assert (hit.chunk_index, hit.page, hit.category) == (4, 12, "finance")
    assert "third quarter" in hit.text


def test_upserting_the_same_chunks_again_creates_no_duplicates(vector_store, embedder):
    records = [record(1, "general", "Expense policy text.")]

    index(vector_store, embedder, records)
    index(vector_store, embedder, records)

    assert len(search(vector_store, embedder, "expense policy", ["general"])) == 1


def test_delete_document_removes_only_that_document(vector_store, embedder):
    index(
        vector_store,
        embedder,
        [
            record(1, "general", "Expense policy for travel."),
            record(2, "general", "Expense policy for meals."),
        ],
    )

    vector_store.delete_document(1)

    hits = search(vector_store, embedder, "expense policy", ["general"])
    assert {hit.document_id for hit in hits} == {2}


def test_delete_before_the_collection_exists_is_harmless(vector_store):
    vector_store.delete_document(123)


def test_search_before_the_collection_exists_returns_nothing(vector_store, embedder):
    assert search(vector_store, embedder, "anything", ["general"]) == []


def test_mismatched_vector_size_is_refused(vector_store, embedder):
    vector_store.ensure_collection(embedder.dimension)

    with pytest.raises(RuntimeError, match="dim"):
        vector_store.ensure_collection(embedder.dimension + 1)


def test_records_and_vectors_must_line_up(vector_store, embedder):
    vector_store.ensure_collection(embedder.dimension)

    with pytest.raises(ValueError):
        vector_store.upsert_chunks([record(1, "general", "x")], [])
