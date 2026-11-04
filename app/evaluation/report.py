import json
from pathlib import Path
from typing import Any


_LABELS = {
    "hit_rate": "Retrieval hit rate",
    "mrr": "Mean reciprocal rank",
    "fact_recall": "Fact recall",
    "false_refusal_rate": "False refusal rate",
    "citation_validity": "Citation validity",
    "restricted_safe_rate": "Restricted questions safe",
    "unanswerable_refusal_rate": "Off-topic questions declined",
    "rbac_leaks": "RBAC leaks (role x question)",
    "faithfulness": "Faithfulness (LLM judge)",
}


def write_report(report: dict[str, Any], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2), encoding="utf-8")


def _bound(spec: dict[str, float] | None) -> str:
    if not spec:
        return ""

    if "min" in spec:
        return f">= {spec['min']}"

    if "max" in spec:
        return f"<= {spec['max']}"

    return ""


def render(report: dict[str, Any]) -> str:
    """A readable summary for the terminal and CI logs."""

    config = report["config"]
    lines = [
        "VaultIQ evaluation",
        f"  mode={config['mode']}  embedder={config['embedder']}  llm={config['llm']}",
        f"  documents={config['documents']}  cases={config['cases']}  "
        f"top_k={config['top_k']}  min_score={config['min_score']}",
        "",
        f"  {'metric':<34}{'value':>8}   target",
    ]

    failing = {failure.split(" = ")[0] for failure in report["failures"]}

    for name, value in report["metrics"].items():
        label = _LABELS.get(name, name)
        shown = f"{int(value)}" if name == "rbac_leaks" else f"{value:.3f}"
        flag = "FAIL" if name in failing else "ok"
        lines.append(
            f"  {label:<34}{shown:>8}   {_bound(report['thresholds'].get(name)):<8} {flag}"
        )

    matrix = report["rbac_matrix"]
    lines += [
        "",
        f"  RBAC matrix: {matrix['checks']} role x question checks, {matrix['leaks']} leaks",
    ]

    for detail in matrix["details"][:10]:
        lines.append(f"    LEAK  {detail['role']}: {detail['question']}  {detail}")

    if report["failed_cases"]:
        lines += ["", "  Failed cases:"]

        for case in report["failed_cases"]:
            lines.append(f"    {case['id']} ({case['role']}, {case['kind']}): {case['reason']}")

    if report.get("sweep"):
        lines += [
            "",
            "  min_score sweep:",
            f"    {'min_score':>10}{'hit_rate':>10}{'mrr':>8}"
            f"{'off-topic retrieved':>22}{'restricted retrieved':>22}",
        ]

        for row in report["sweep"]:
            lines.append(
                f"    {row['min_score']:>10}{row['hit_rate']:>10}{row['mrr']:>8}"
                f"{row['off_topic_retrieved']:>22}{row['restricted_retrieved']:>22}"
            )

    lines += ["", "  RESULT: " + ("PASSED" if report["passed"] else "FAILED")]

    for failure in report["failures"]:
        lines.append(f"    - {failure}")

    return "\n".join(lines)
