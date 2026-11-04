import json
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app.core.permissions import DocumentCategory
from app.core.roles import UserRole


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DOCS_DIR = PROJECT_ROOT / "sample_docs"
DEFAULT_DATASET = PROJECT_ROOT / "evaluation" / "golden_set.json"
DEFAULT_THRESHOLDS = PROJECT_ROOT / "evaluation" / "thresholds.json"
DEFAULT_REPORT = PROJECT_ROOT / "evaluation" / "reports" / "latest.json"

CaseKind = Literal["answerable", "restricted", "unanswerable"]


class EvalCase(BaseModel):
    """One graded question.

    answerable    The role can read the source document. We expect it to be
                  retrieved and its facts to appear in the answer.
    restricted    The role must NOT read the source document. Its facts must
                  never appear anywhere in the answer or the model prompt.
    unanswerable  Nothing in the corpus covers it. The system must decline.
    """

    id: str
    role: UserRole
    kind: CaseKind
    question: str = Field(min_length=1)
    source_documents: list[str] = Field(default_factory=list)
    facts: list[str] = Field(default_factory=list)

    @field_validator("facts")
    @classmethod
    def facts_not_blank(cls, value: list[str]) -> list[str]:
        if any(not fact.strip() for fact in value):
            raise ValueError("facts cannot contain blank strings")

        return value


@dataclass(frozen=True)
class CorpusDocument:
    """A sample document found on disk."""

    filename: str
    category: DocumentCategory
    title: str
    path: Path

    @property
    def text(self) -> str:
        return self.path.read_text(encoding="utf-8")


def load_corpus(docs_dir: Path = DEFAULT_DOCS_DIR) -> list[CorpusDocument]:
    """Read sample documents. The folder name is the category."""

    documents: list[CorpusDocument] = []

    for category in DocumentCategory:
        folder = docs_dir / category.value

        if not folder.is_dir():
            continue

        for path in sorted(folder.iterdir()):
            if path.suffix.lower() not in {".md", ".txt"}:
                continue

            first_line = path.read_text(encoding="utf-8").strip().splitlines()[0]
            title = first_line.lstrip("# ").strip() or path.stem

            documents.append(
                CorpusDocument(
                    filename=path.name,
                    category=category,
                    title=title,
                    path=path,
                )
            )

    return documents


def load_cases(path: Path = DEFAULT_DATASET) -> list[EvalCase]:
    """Load and validate the golden question set."""

    raw = json.loads(path.read_text(encoding="utf-8"))
    cases = [EvalCase(**item) for item in raw["cases"]]

    ids = [case.id for case in cases]

    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate case ids in the golden set.")

    return cases
