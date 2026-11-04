import math

from app.vectorstore.embeddings import HashEmbedder


def cosine(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True))


def test_vectors_have_the_requested_size_and_unit_length():
    embedder = HashEmbedder(dimension=128)

    vector = embedder.embed_query("Quarterly revenue forecast")

    assert len(vector) == 128
    assert math.isclose(math.sqrt(sum(v * v for v in vector)), 1.0, rel_tol=1e-9)


def test_same_text_gives_the_same_vector_every_time():
    embedder = HashEmbedder()

    assert embedder.embed_query("expense policy") == embedder.embed_query("expense policy")


def test_related_text_is_closer_than_unrelated_text():
    embedder = HashEmbedder()

    query = embedder.embed_query("how many days of parental leave")
    related = embedder.embed_documents(["Parental leave is 90 days for new parents."])[0]
    unrelated = embedder.embed_documents(["Server room cooling maintenance schedule."])[0]

    assert cosine(query, related) > cosine(query, unrelated)


def test_text_with_no_usable_words_still_returns_a_valid_vector():
    vector = HashEmbedder(dimension=64).embed_query("the of and")

    assert math.isclose(sum(v * v for v in vector), 1.0)


def test_documents_and_queries_use_the_same_space():
    embedder = HashEmbedder()

    assert embedder.embed_documents(["budget review"])[0] == embedder.embed_query("budget review")
