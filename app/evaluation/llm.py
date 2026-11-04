import re

from app.llm.base import LLMClient


# Matches the numbered excerpts built by app.llm.prompts.format_context.
_BLOCK = re.compile(
    r"^\[(\d+)\] [^\n]*\n(.*?)(?=^\[\d+\] |\Z)",
    re.MULTILINE | re.DOTALL,
)


class ExtractiveLLM:
    """A deterministic stand-in for a language model.

    It answers by quoting the excerpts it was given, each followed by its
    citation number. That makes offline evaluation fully repeatable, and it
    tests everything around the model: retrieval, filtering, prompt building
    and citation handling. It cannot tell us how good a real model is, which
    is what the "configured" mode is for.
    """

    def generate(self, messages: list[dict[str, str]]) -> str:
        content = messages[-1]["content"]
        context = content.split("Context:\n", 1)[-1].split("\n\nQuestion:", 1)[0]

        parts = [f"{' '.join(body.split())} [{number}]" for number, body in _BLOCK.findall(context)]

        return " ".join(parts) if parts else "No context was provided."


class RecordingLLM:
    """Wraps another model and remembers everything it was sent.

    The evaluation scans these prompts for restricted facts. If a restricted
    fact ever reaches the model, that is a leak even when the final answer
    happens not to repeat it.
    """

    def __init__(self, inner: LLMClient) -> None:
        self._inner = inner
        self.prompts: list[str] = []

    def generate(self, messages: list[dict[str, str]]) -> str:
        self.prompts.append("\n".join(m["content"] for m in messages))
        return self._inner.generate(messages)

    def take_prompts(self) -> str:
        """Return and clear the prompts recorded since the last call."""

        text = "\n".join(self.prompts)
        self.prompts = []
        return text


_JUDGE_PROMPT = (
    "You are a strict grader. Decide whether the ANSWER is fully supported by "
    "the CONTEXT. Reply with exactly one word: PASS if every claim in the "
    "answer is supported by the context, otherwise FAIL.\n\n"
    "CONTEXT:\n{context}\n\nANSWER:\n{answer}"
)


def judge_faithfulness(judge: LLMClient, *, context: str, answer: str) -> bool | None:
    """Ask a model whether the answer is supported by its context.

    Returns True (PASS), False (FAIL) or None when the reply is unclear.
    """

    reply = judge.generate(
        [
            {
                "role": "user",
                "content": _JUDGE_PROMPT.format(context=context, answer=answer),
            }
        ]
    )

    verdict = reply.strip().upper()

    if verdict.startswith("PASS"):
        return True

    if verdict.startswith("FAIL"):
        return False

    return None
