from typing import Protocol


class LLMError(Exception):
    """Raised when the language model could not produce an answer."""


class LLMNotConfiguredError(LLMError):
    """Raised when no LLM credentials have been set up."""


class LLMClient(Protocol):
    """Anything that can turn chat messages into a reply."""

    def generate(self, messages: list[dict[str, str]]) -> str: ...
