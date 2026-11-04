import httpx
import pytest

from app.llm.base import LLMError, LLMNotConfiguredError
from app.llm.groq import GroqClient, UnconfiguredLLM


def make_client(handler, monkeypatch):
    """Build a GroqClient whose HTTP calls go to `handler` instead of the internet."""

    sleeps: list[float] = []
    monkeypatch.setattr("app.llm.groq.time.sleep", sleeps.append)

    client = GroqClient(
        api_key="gsk_super_secret_key",
        model="test-model",
        base_url="https://groq.test/openai/v1",
        timeout_seconds=5,
        max_tokens=100,
    )
    client._client = httpx.Client(
        base_url="https://groq.test/openai/v1",
        transport=httpx.MockTransport(handler),
    )
    client.sleeps = sleeps
    return client


def ok(text="The answer."):
    return httpx.Response(200, json={"choices": [{"message": {"content": text}}]})


MESSAGES = [{"role": "user", "content": "hi"}]


def test_successful_reply_is_returned_trimmed(monkeypatch):
    client = make_client(lambda request: ok("  Answer [1].  \n"), monkeypatch)

    assert client.generate(MESSAGES) == "Answer [1]."


def test_request_uses_the_configured_model_and_a_low_temperature(monkeypatch):
    seen = {}

    def handler(request):
        import json

        seen.update(json.loads(request.content))
        return ok()

    make_client(handler, monkeypatch).generate(MESSAGES)

    assert seen["model"] == "test-model"
    assert seen["messages"] == MESSAGES
    assert seen["max_completion_tokens"] == 100
    assert seen["temperature"] <= 0.2


def test_rate_limited_requests_are_retried_with_backoff(monkeypatch):
    responses = iter([httpx.Response(429), httpx.Response(503), ok("Recovered.")])
    client = make_client(lambda request: next(responses), monkeypatch)

    assert client.generate(MESSAGES) == "Recovered."
    assert client.sleeps == [0.5, 1.0]


def test_client_errors_are_not_retried(monkeypatch):
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(401)

    client = make_client(handler, monkeypatch)

    with pytest.raises(LLMError):
        client.generate(MESSAGES)

    assert len(calls) == 1


def test_gives_up_after_three_attempts(monkeypatch):
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(500)

    client = make_client(handler, monkeypatch)

    with pytest.raises(LLMError):
        client.generate(MESSAGES)

    assert len(calls) == 3


def test_timeouts_are_retried_then_reported(monkeypatch):
    def handler(request):
        raise httpx.ConnectTimeout("too slow", request=request)

    client = make_client(handler, monkeypatch)

    with pytest.raises(LLMError):
        client.generate(MESSAGES)


def test_malformed_replies_are_reported_cleanly(monkeypatch):
    client = make_client(lambda request: httpx.Response(200, json={"oops": 1}), monkeypatch)

    with pytest.raises(LLMError):
        client.generate(MESSAGES)


def test_error_messages_never_contain_the_api_key(monkeypatch):
    client = make_client(lambda request: httpx.Response(500), monkeypatch)

    with pytest.raises(LLMError) as exc_info:
        client.generate(MESSAGES)

    assert "gsk_super_secret_key" not in str(exc_info.value)


def test_unconfigured_llm_raises_a_helpful_error():
    with pytest.raises(LLMNotConfiguredError, match="GROQ_API_KEY"):
        UnconfiguredLLM().generate(MESSAGES)


# --- Reasoning models and clearer failures ------------------------------------


def sent_payload(monkeypatch, **kwargs):
    import json

    seen = {}

    def handler(request):
        seen.update(json.loads(request.content))
        return ok()

    client = make_client(handler, monkeypatch)
    client._reasoning_effort = kwargs.get("effort")
    client.generate(MESSAGES)
    return seen


def test_reasoning_effort_is_sent_when_configured(monkeypatch):
    assert sent_payload(monkeypatch, effort="low")["reasoning_effort"] == "low"


@pytest.mark.parametrize("effort", [None, ""])
def test_reasoning_effort_is_left_out_when_not_configured(monkeypatch, effort):
    # Models without reasoning reject the field, so it must be absent.
    assert "reasoning_effort" not in sent_payload(monkeypatch, effort=effort)


@pytest.mark.parametrize("content", ["", "   ", None])
def test_an_empty_reply_is_an_error_not_the_word_none(monkeypatch, content):
    client = make_client(
        lambda request: httpx.Response(200, json={"choices": [{"message": {"content": content}}]}),
        monkeypatch,
    )

    with pytest.raises(LLMError):
        client.generate(MESSAGES)


def test_the_log_explains_a_missing_model(monkeypatch, caplog):
    body = {"error": {"message": "The model `old-model` does not exist or you do not have access."}}
    client = make_client(lambda request: httpx.Response(404, json=body), monkeypatch)

    with caplog.at_level("ERROR"), pytest.raises(LLMError):
        client.generate(MESSAGES)

    assert "HTTP 404" in caplog.text
    assert "old-model" in caplog.text
    # A 404 is not temporary, so there is nothing to retry.
    assert client.sleeps == []


def test_a_failure_without_details_is_still_logged(monkeypatch, caplog):
    client = make_client(lambda request: httpx.Response(400, text="not json"), monkeypatch)

    with caplog.at_level("ERROR"), pytest.raises(LLMError):
        client.generate(MESSAGES)

    assert "HTTP 400: no details" in caplog.text


def test_the_api_key_never_reaches_the_log(monkeypatch, caplog):
    client = make_client(
        lambda request: httpx.Response(401, json={"error": {"message": "bad"}}), monkeypatch
    )

    with caplog.at_level("DEBUG"), pytest.raises(LLMError):
        client.generate(MESSAGES)

    assert "gsk_super_secret_key" not in caplog.text
