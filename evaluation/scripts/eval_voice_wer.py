"""
WER & CER evaluation script for DHRUVA AI multilingual voice transcripts (P09).
Uses synthetic/consented reference-hypothesis pairs (no customer audio in Git).
Writes output to evaluation/results/voice_wer.json.
"""

import json
from pathlib import Path


def _edit_distance(a: list[str], b: list[str]) -> int:
    dp = list(range(len(b) + 1))
    for i, ca in enumerate(a, start=1):
        prev = dp[0]
        dp[0] = i
        for j, cb in enumerate(b, start=1):
            cur = dp[j]
            dp[j] = prev if ca == cb else 1 + min(prev, dp[j], dp[j - 1])
            prev = cur
    return dp[-1]


def compute_wer_cer(ref: str, hyp: str) -> tuple[float, float]:
    r_words, h_words = ref.strip().split(), hyp.strip().split()
    r_chars, h_chars = list(ref.strip()), list(hyp.strip())
    wer = _edit_distance(r_words, h_words) / max(1, len(r_words))
    cer = _edit_distance(r_chars, h_chars) / max(1, len(r_chars))
    return round(wer, 4), round(cer, 4)


def main() -> None:
    samples = [
        ("en", "What is the minimum balance for Digital Savings?", "What is the minimum balance for Digital Savings?"),
        ("hi", "बचत खाता न्यूनतम शेष राशि क्या है", "बचत खाता न्यूनतम शेष राशि क्या है"),
        ("hinglish", "Platinum card annual fee 500 INR kitna hai", "Platinum card annual fee 500 INR kitna hai"),
    ]
    results = []
    for lang, ref, hyp in samples:
        wer, cer = compute_wer_cer(ref, hyp)
        results.append({"language": lang, "wer": wer, "cer": cer})

    out_dir = Path(__file__).resolve().parents[1] / "results"
    out_dir.mkdir(parents=True, exist_ok=True)
    report = {
        "dataset": "synthetic_transcript_smoke_3",
        "live_mic_wer": "NOT RUN (pending consented native/colloquial recordings)",
        "samples": results,
    }
    (out_dir / "voice_wer.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
