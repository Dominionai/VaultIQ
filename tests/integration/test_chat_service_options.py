"""Chat service options used by the evaluation: no cache, and top_k/min_score overrides."""

import fakeredis
import pytest

from app.chat.service import answer_question


@pytest.fixture
def redis_client():
    return fakeredis.FakeRedis(decode_responses=True)


@pytest.fixture
def ask(db_session, embedder, vector_store, fake_llm, make_user):
    user, _ = make_user("employee")

    def _ask(question, *, redis_client=None, **options):
        return answer_question(
            db_session,
            redis_client,
            user=user,
            question=question,
            history=[],
            embedder=embedder,
            vector_store=vector_store,
            llm=fake_llm,
            **options,
        )

    return _ask


def test_without_redis_every_question_reaches_the_model(index_document, ask, fake_llm):
    index_document("general", "Annual leave is twenty one days for every employee.")

    first = ask("how many days of annual leave", redis_client=None)
    second = ask("how many days of annual leave", redis_client=None)

    assert first.cached is False and second.cached is False
    assert len(fake_llm.calls) == 2


def test_with_redis_the_second_identical_question_is_cached(
    index_document, ask, fake_llm, redis_client
):
    index_document("general", "Annual leave is twenty one days for every employee.")

    ask("how many days of annual leave", redis_client=redis_client)
    second = ask("how many days of annual leave", redis_client=redis_client)

    assert second.cached is True
    assert len(fake_llm.calls) == 1


def test_top_k_limits_the_number_of_sources(index_document, ask):
    for number in range(4):
        index_document("general", f"Leave policy section {number}: leave rules apply to staff.")

    one = ask("leave policy rules", top_k=1, min_score=0.0)
    several = ask("leave policy rules", top_k=4, min_score=0.0)

    assert len(one.sources) == 1
    assert len(several.sources) > 1


def test_min_score_override_turns_a_weak_match_into_a_refusal(index_document, ask, fake_llm):
    index_document("general", "Annual leave is twenty one days for every employee.")

    permissive = ask("annual leave days", min_score=0.0)
    strict = ask("annual leave days", min_score=0.99)

    assert permissive.sources
    assert strict.sources == []
    # The strict question never reached the model.
    assert len(fake_llm.calls) == 1


def test_drop_collection_removes_the_indexed_chunks(index_document, vector_store, embedder):
    index_document("general", "Annual leave is twenty one days for every employee.")
    query = embedder.embed_query("annual leave")
    assert vector_store.search(query, categories=["general"], limit=3, min_score=0.0)

    vector_store.drop_collection()

    assert not vector_store._client.collection_exists(vector_store._collection)


def test_drop_collection_is_safe_to_call_twice(vector_store, embedder):
    vector_store.ensure_collection(embedder.dimension)

    vector_store.drop_collection()
    vector_store.drop_collection()


# --- Which sources the answer actually uses ------------------------------------


@pytest.fixture
def three_leave_documents(index_document):
    for number in range(3):
        index_document("general", f"Leave policy section {number}: leave rules apply to staff.")


def test_only_cited_sources_are_marked_as_cited(three_leave_documents, ask, fake_llm):
    fake_llm.reply = "Leave rules apply to staff [2]."

    result = ask("leave policy rules", min_score=0.0)

    assert len(result.sources) == 3
    assert [source.cited for source in result.sources] == [False, True, False]


def test_an_answer_with_no_citations_marks_nothing_as_cited(three_leave_documents, ask, fake_llm):
    # This is how a model-written "I could not find the answer" looks.
    fake_llm.reply = "I could not find the answer in the documents this user can access."

    result = ask("leave policy rules", min_score=0.0)

    assert result.sources
    assert not any(source.cited for source in result.sources)


def test_a_citation_to_a_source_that_does_not_exist_marks_nothing(
    three_leave_documents, ask, fake_llm
):
    fake_llm.reply = "Rules apply [9]."

    result = ask("leave policy rules", min_score=0.0)

    assert not any(source.cited for source in result.sources)


def test_the_cited_flag_survives_the_answer_cache(
    three_leave_documents, ask, fake_llm, redis_client
):
    fake_llm.reply = "Leave rules apply to staff [3]."

    ask("leave policy rules", redis_client=redis_client, min_score=0.0)
    cached = ask("leave policy rules", redis_client=redis_client, min_score=0.0)

    assert cached.cached is True
    assert [source.cited for source in cached.sources] == [False, False, True]


def test_answers_cached_before_the_flag_existed_still_load():
    from app.chat.service import ChatSource

    old_entry = {
        "document_id": 1,
        "title": "Old",
        "category": "general",
        "page": None,
        "score": 0.9,
        "snippet": "text",
    }

    assert ChatSource(**old_entry).cited is True


def test_the_api_exposes_the_cited_flag(client, make_user, index_document, fake_llm):
    index_document("general", "Annual leave is twenty one days for every employee.")
    fake_llm.reply = "It is twenty one days [1]."
    _, headers = make_user("employee")

    body = client.post("/chat", headers=headers, json={"question": "annual leave days"}).json()

    assert body["sources"]
    assert body["sources"][0]["cited"] is True


def test_a_model_that_cites_with_lenticular_brackets_still_gets_sources_shown(
    three_leave_documents, ask, fake_llm
):
    # gpt-oss writes 【2】. The answer is rewritten to [2] and that source counts as cited.
    fake_llm.reply = "Leave rules apply to staff 【2】."

    result = ask("leave policy rules", min_score=0.0)

    assert result.answer == "Leave rules apply to staff [2]."
    assert [source.cited for source in result.sources] == [False, True, False]
