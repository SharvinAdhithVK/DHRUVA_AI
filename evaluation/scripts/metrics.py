"""
Scoring and statistical metrics for DHRUVA AI evaluation (HB §16B).
Implements 95% Wilson score confidence intervals and zero-denominator N/A handling.
"""

import math


def wilson_ci(successes: int, total: int, z: float = 1.959964) -> dict:
    """
    Compute proportion and 95% Wilson score confidence interval.
    Returns N/A when denominator is 0 (never 100%).
    """
    if total <= 0:
        return {
            "numerator": successes,
            "denominator": total,
            "rate": "N/A",
            "ci_95_low": "N/A",
            "ci_95_high": "N/A",
        }
    p = successes / total
    z2 = z * z
    denom = 1.0 + z2 / total
    center = (p + z2 / (2.0 * total)) / denom
    half = (z * math.sqrt((p * (1.0 - p) / total) + (z2 / (4.0 * total * total)))) / denom
    return {
        "numerator": successes,
        "denominator": total,
        "rate": round(p, 4),
        "ci_95_low": round(max(0.0, center - half), 4),
        "ci_95_high": round(min(1.0, center + half), 4),
    }


def compute_recall_at_k(gold_ids: list[str], retrieved_ids: list[str], k: int) -> float | None:
    if not gold_ids:
        return None
    top = set(retrieved_ids[:k])
    hits = sum(1 for g in gold_ids if g in top)
    return hits / len(gold_ids)
