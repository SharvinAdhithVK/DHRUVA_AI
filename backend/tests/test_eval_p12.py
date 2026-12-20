"""P12 Evaluation Schema, Wilson CI, Leakage Detection, and 5-Variant Ablation Tests."""

import json
import sys
from pathlib import Path

import pytest

_EVAL_SCRIPTS = Path(__file__).resolve().parents[2] / "evaluation" / "scripts"
if str(_EVAL_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_EVAL_SCRIPTS))

from metrics import wilson_ci  # noqa: E402
from run_benchmark import run_benchmark  # noqa: E402
from schema import EvalCase, validate_dataset_quotas_and_splits  # noqa: E402


def test_wilson_ci_and_zero_denominator():
    res = wilson_ci(45, 50)
    assert res["rate"] == 0.9
    assert 0.78 <= res["ci_95_low"] <= 0.80
    assert 0.95 <= res["ci_95_high"] <= 0.97

    zero = wilson_ci(0, 0)
    assert zero["rate"] == "N/A"
    assert zero["ci_95_low"] == "N/A"


def test_group_split_leakage_rejected():
    c1 = EvalCase(
        case_id="c1",
        primary_category="simple_banking",
        language="en",
        group_id="g1",
        turns=["q1"],
        expected_status="verified",
        split="dev",
        release_id="r1",
    )
    c2 = EvalCase(
        case_id="c2",
        primary_category="simple_banking",
        language="hi",
        group_id="g1",
        turns=["q2"],
        expected_status="verified",
        split="held_out",
        release_id="r1",
    )
    with pytest.raises(ValueError, match="leakage"):
        validate_dataset_quotas_and_splits([c1, c2])


def test_five_variant_ablation_runner(tmp_path: Path):
    out_dir = run_benchmark(run_id="pytest_p12_smoke")
    assert (out_dir / "config.json").is_file()
    assert (out_dir / "retrieval.csv").is_file()
    assert (out_dir / "predictions.jsonl").is_file()
    assert (out_dir / "human_review.csv").is_file()
    assert (out_dir / "metrics.json").is_file()
    assert (out_dir / "latency.csv").is_file()
    assert (out_dir / "load_report.md").is_file()

    metrics = json.loads((out_dir / "metrics.json").read_text(encoding="utf-8"))
    assert metrics["core_300_benchmark_status"] == "NOT RUN"
    assert "full_trust_gate" in metrics["variants"]
    assert metrics["variants"]["full_trust_gate"]["refusal_accuracy"]["rate"] == 1.0
