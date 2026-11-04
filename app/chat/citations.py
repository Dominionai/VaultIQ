"""Citation handling: models write the same citation in different bracket styles.

The prompt asks for "[1]", but some models (gpt-oss, for one) answer with "【1】",
"【1†L3-L5】" or "[1, 2]". Everything downstream (clickable citations in the UI,
which sources count as cited, the evaluation) expects plain "[n]", so the answer
is normalised once, right after the model replies.
"""

import re


# An opening bracket (ASCII, full-width or lenticular), numbers separated by commas,
# an optional "†..." location suffix, then a closing bracket.
_ANY_CITATION = re.compile(
    r"[\[【［〔]\s*(\d+(?:\s*[,，、]\s*\d+)*)\s*(?:†[^\]】］〕]*)?[\]】］〕]"
)

# The normalised form.
CITATION = re.compile(r"\[(\d+)\]")


def normalize_citations(text: str) -> str:
    """Rewrite every citation style as "[n]", splitting lists: "[1, 2]" becomes "[1][2]"."""

    def rewrite(match: re.Match[str]) -> str:
        numbers = re.findall(r"\d+", match.group(1))
        return "".join(f"[{number}]" for number in numbers)

    return _ANY_CITATION.sub(rewrite, text)


def cited_numbers(text: str) -> set[int]:
    """The excerpt numbers an answer cites. Expects normalised text."""

    return {int(number) for number in CITATION.findall(text)}
