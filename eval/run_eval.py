"""Reproducible evaluation entrypoint.

Run from the appcompiler/ directory:

    python -m eval.run_eval

Compiles all 20 scenarios through the real pipeline (deterministic scripted
LLM), prints the dashboard, verifies determinism, and writes:
    eval/metrics.json   machine-readable results
    eval/report.md      human-readable report
"""

from __future__ import annotations

import os

from .dataset import DATASET
from .metrics_collector import MetricsCollector
from .runner import EvaluationRunner

_HERE = os.path.dirname(__file__)


def main() -> None:
    runner = EvaluationRunner()
    records = runner.run_all(DATASET)
    determinism = runner.determinism_check(DATASET)

    collector = MetricsCollector(records)
    print(collector.dashboard(determinism_ratio=determinism))

    json_path = os.path.join(_HERE, "metrics.json")
    report_path = os.path.join(_HERE, "report.md")
    collector.write_json(json_path, determinism_ratio=determinism)
    collector.write_report(report_path, determinism_ratio=determinism)
    print(f"\nWrote {json_path}")
    print(f"Wrote {report_path}")


if __name__ == "__main__":
    main()
