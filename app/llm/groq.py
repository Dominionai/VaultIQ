import logging
import time

import httpx

from app.llm.base import LLMError, LLMNotConfiguredError


logger = logging.getLogger(__name__)

_RETRYABLE_STATUS = {429, 500, 502, 503, 504}
_MAX_ATTEMPTS = 3


def _error_message(response: httpx.Response) -> str:
    """Groq's own explanation of a failure, shortened. Never includes the request."""

    try:
        message = response.json()["error"]["message"]
    except (KeyError, TypeError, ValueError):
        return "no details"

    return str(message)[:200]


class GroqClient:
    """Call Groq's OpenAI-compatible chat completions API."""

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        base_url: str,
        timeout_seconds: float,
        max_tokens: int,
        reasoning_effort: str | None = None,
    ) -> None:
        self._model = model
        self._max_tokens = max_tokens
        self._reasoning_effort = reasoning_effort
        self._client = httpx.Client(
            base_url=base_url,
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=timeout_seconds,
        )

    def generate(self, messages: list[dict[str, str]]) -> str:
        payload = {
            "model": self._model,
            "messages": messages,
            # Low temperature keeps answers close to the source documents.
            "temperature": 0.1,
            # For reasoning models this limit also covers their hidden thinking.
            "max_completion_tokens": self._max_tokens,
        }

        # Only reasoning models accept this; leave it unset for the others.
        if self._reasoning_effort:
            payload["reasoning_effort"] = self._reasoning_effort

        last_error = "unknown error"

        for attempt in range(_MAX_ATTEMPTS):
            try:
                response = self._client.post("/chat/completions", json=payload)
            except httpx.HTTPError as exc:
                last_error = type(exc).__name__
            else:
                if response.status_code == 200:
                    return self._extract_text(response)

                last_error = f"HTTP {response.status_code}: {_error_message(response)}"

                if response.status_code not in _RETRYABLE_STATUS:
                    break

            if attempt < _MAX_ATTEMPTS - 1:
                # Wait 0.5s, then 1s, before trying again.
                time.sleep(0.5 * (2**attempt))

        logger.error("Groq request failed: %s", last_error)
        raise LLMError("The language model request failed.")

    @staticmethod
    def _extract_text(response: httpx.Response) -> str:
        try:
            text = response.json()["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise LLMError("The language model returned an unexpected reply.") from exc

        # A reasoning model that runs out of tokens while thinking returns no text.
        if not isinstance(text, str) or not text.strip():
            logger.error("Groq returned an empty answer (token limit reached while reasoning?)")
            raise LLMError("The language model returned an empty reply.")

        return text.strip()


class UnconfiguredLLM:
    """Stands in when GROQ_API_KEY is not set, so the app still starts."""

    def generate(self, messages: list[dict[str, str]]) -> str:
        raise LLMNotConfiguredError("The language model is not configured. Set GROQ_API_KEY.")
