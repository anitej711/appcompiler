"""Metrics collection + summary dashboard.

Turns per-scenario RunRecords into the headline metrics (success rate, repair
rate, validation failures, latency, retries), a console dashboard, and
machine-readable artifacts (metrics.json + report.md) for reproducible runs.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from typing import Dict, List, Optional


@dataclass
class RunRecord:
    id: str
    prompt: str
    kind: str
    category: Optional[str]
    expected: str
    success: bool
    matched_expected: bool
    pre_repair_errors: int      # validation failures before repair
    repaired: bool
    repair_iterations: int
    retries: int
    latency_ms: float
    final_valid: bool
    spec_hash: str
    error: Optional[str] = None


def _percentile(values: List[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    k = max(0, min(len(ordered) - 1, int(round((pct / 100.0) * (len(ordered) - 1)))))
    return ordered[k]


class MetricsCollector:
    def __init__(self, records: List[RunRecord]):
        self.records = records

    # -- aggregate ---------------------------------------------------------
    def summary(self) -> Dict:
        n = len(self.records) or 1
        latencies = [r.latency_ms for r in self.records]
        successes = sum(r.success for r in self.records)
        repaired = sum(r.repaired for r in self.records)
        val_failures = sum(1 for r in self.records if r.pre_repair_errors > 0)
        total_pre_errors = sum(r.pre_repair_errors for r in self.records)
        retries = sum(r.retries for r in self.records)
        matched = sum(r.matched_expected for r in self.records)

        return {
            "total": len(self.records),
            "success_rate": round(successes / n, 4),
            "expected_match_rate": round(matched / n, 4),
            "repair_rate": round(repaired / n, 4),
            "validation_failure_rate": round(val_failures / n, 4),
            "scenarios_with_validation_failures": val_failures,
            "total_pre_repair_errors": total_pre_errors,
            "total_retries": retries,
            "avg_retries": round(retries / n, 3),
            "avg_latency_ms": round(sum(latencies) / n, 3),
            "p95_latency_ms": round(_percentile(latencies, 95), 3),
            "max_latency_ms": round(max(latencies, default=0.0), 3),
        }

    def by_category(self) -> Dict[str, Dict]:
        groups: Dict[str, List[RunRecord]] = {}
        for r in self.records:
            key = r.category or r.kind
            groups.setdefault(key, []).append(r)
        out = {}
        for key, recs in sorted(groups.items()):
            n = len(recs)
            out[key] = {
                "count": n,
                "success": sum(x.success for x in recs),
                "repaired": sum(x.repaired for x in recs),
                "val_failures": sum(1 for x in recs if x.pre_repair_errors > 0),
                "avg_latency_ms": round(sum(x.latency_ms for x in recs) / n, 3),
            }
        return out

    # -- rendering ---------------------------------------------------------
    def dashboard(self, determinism_ratio: Optional[float] = None) -> str:
        s = self.summary()
        lines = []
        lines.append("=" * 64)
        lines.append(" APPLICATION COMPILER — EVALUATION DASHBOARD")
        lines.append("=" * 64)
        lines.append(f"  scenarios .............. {s['total']}")
        lines.append(f"  success rate ........... {s['success_rate']*100:5.1f}%  "
                     f"({sum(r.success for r in self.records)}/{s['total']})")
        lines.append(f"  matches expected ....... {s['expected_match_rate']*100:5.1f}%")
        lines.append(f"  repair rate ............ {s['repair_rate']*100:5.1f}%  "
                     f"({sum(r.repaired for r in self.records)}/{s['total']})")
        lines.append(f"  validation failures .... {s['scenarios_with_validation_failures']} scenarios, "
                     f"{s['total_pre_repair_errors']} critical errors (pre-repair)")
        lines.append(f"  retries ................ {s['total_retries']} total, {s['avg_retries']} avg")
        lines.append(f"  latency ................ avg {s['avg_latency_ms']}ms | "
                     f"p95 {s['p95_latency_ms']}ms | max {s['max_latency_ms']}ms")
        if determinism_ratio is not None:
            lines.append(f"  determinism ............ {determinism_ratio*100:5.1f}% "
                         f"identical spec_hash across 2 runs")
        lines.append("-" * 64)
        lines.append(f"  {'CATEGORY':<16}{'N':>3} {'OK':>4} {'REPAIR':>7} {'VALFAIL':>8} {'LAT(ms)':>9}")
        for cat, c in self.by_category().items():
            lines.append(f"  {cat:<16}{c['count']:>3} {c['success']:>4} "
                         f"{c['repaired']:>7} {c['val_failures']:>8} {c['avg_latency_ms']:>9.2f}")
        lines.append("-" * 64)
        lines.append(f"  {'SCENARIO':<28}{'EXPECT':>9}{'RESULT':>9}{'REPAIR':>7}{'ERR':>5}")
        for r in self.records:
            result = "OK" if r.success else "FAIL"
            flag = "" if r.matched_expected else " !"
            lines.append(f"  {r.id:<28}{r.expected:>9}{result:>9}"
                         f"{('yes' if r.repaired else '-'):>7}{r.pre_repair_errors:>5}{flag}")
        lines.append("=" * 64)
        return "\n".join(lines)

    # -- artifacts ---------------------------------------------------------
    def write_json(self, path: str, determinism_ratio: Optional[float] = None) -> None:
        payload = {
            "summary": self.summary(),
            "determinism_ratio": determinism_ratio,
            "by_category": self.by_category(),
            "records": [asdict(r) for r in self.records],
        }
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=2)

    def write_report(self, path: str, determinism_ratio: Optional[float] = None) -> None:
        s = self.summary()
        md = []
        md.append("# Evaluation Report\n")
        md.append("## Headline metrics\n")
        md.append("| metric | value |")
        md.append("|---|---|")
        md.append(f"| Scenarios | {s['total']} |")
        md.append(f"| Success rate | {s['success_rate']*100:.1f}% |")
        md.append(f"| Repair rate | {s['repair_rate']*100:.1f}% |")
        md.append(f"| Validation failures (scenarios) | {s['scenarios_with_validation_failures']} |")
        md.append(f"| Critical errors repaired (pre-repair total) | {s['total_pre_repair_errors']} |")
        md.append(f"| Total retries | {s['total_retries']} |")
        md.append(f"| Avg latency | {s['avg_latency_ms']} ms |")
        md.append(f"| p95 latency | {s['p95_latency_ms']} ms |")
        if determinism_ratio is not None:
            md.append(f"| Determinism (identical hash ×2) | {determinism_ratio*100:.1f}% |")
        md.append("\n## By category\n")
        md.append("| category | n | success | repaired | val-failures | avg latency (ms) |")
        md.append("|---|---|---|---|---|---|")
        for cat, c in self.by_category().items():
            md.append(f"| {cat} | {c['count']} | {c['success']} | {c['repaired']} "
                      f"| {c['val_failures']} | {c['avg_latency_ms']} |")
        md.append("\n## Per-scenario\n")
        md.append("| id | category | expected | result | repaired | pre-repair errors | latency (ms) |")
        md.append("|---|---|---|---|---|---|---|")
        for r in self.records:
            md.append(f"| {r.id} | {r.category or r.kind} | {r.expected} "
                      f"| {'OK' if r.success else 'FAIL'} | {'yes' if r.repaired else '-'} "
                      f"| {r.pre_repair_errors} | {r.latency_ms:.2f} |")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("\n".join(md) + "\n")
