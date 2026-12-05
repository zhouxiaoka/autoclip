"""v1.7.0 Axe 10 tests: 30-scenario Hell Matrix automated regression gate."""
from __future__ import annotations

import json
import sys
from pathlib import Path

from scripts import verify_success_rate_matrix as matrix


def test_hell_matrix_defines_exactly_30_unique_scenarios_across_6_categories():
    ids = [sid for sid, _cat, _title, _fn in matrix.SCENARIOS]
    cats = {cat for _sid, cat, _title, _fn in matrix.SCENARIOS}
    assert len(ids) == 30
    assert len(set(ids)) == 30
    assert cats == {"media", "codec", "download", "llm", "analysis", "batch"}


def test_hell_matrix_passes_97_percent_gate_and_writes_reports(tmp_path):
    report_json = tmp_path / "hell_matrix.json"
    report_md = tmp_path / "hell_matrix.md"
    exit_code = matrix.main([
        "--min-pass-rate", "0.97",
        "--report", str(report_json),
        "--markdown", str(report_md),
        "--quiet",
    ])
    assert exit_code == 0
    data = json.loads(report_json.read_text(encoding="utf-8"))
    assert data["total"] == 30
    assert data["passed"] >= 29
    assert data["pass_rate"] >= 0.97
    assert data["gate_passed"] is True
    md = report_md.read_text(encoding="utf-8")
    assert "AutoClip v1.7.0 Hell Matrix Report — PASS" in md
    assert "`M01`" in md and "`B30`" in md
