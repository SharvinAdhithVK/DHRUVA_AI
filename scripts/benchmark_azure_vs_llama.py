"""
Controlled Azure OpenAI (gpt-4.1-mini) vs Local Llama3.2:latest Benchmark.
- Uses identical frozen evidence from rel_au_20261219_181553_57db4f.
- Never prints or logs AZURE_OPENAI_API_KEY or full endpoint secrets.
Writes evaluation/results/azure_vs_llama_comparison.json.
"""

import asyncio
import json
import os
import sys
import time
from pathlib import Path

os.environ.setdefault("APP_ENV", "dev")
_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_ROOT / "backend"))
sys.path.insert(0, str(_ROOT))

from openai import AzureOpenAI
from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.providers.llm_structured import ProposedAnswer, _build_prompts
from app.trust.verifier import verify_proposed_claims
from scripts.compare_ollama_models import _pct, build_frozen_cases


async def main() -> None:
    if (
        not settings.AZURE_OPENAI_ENDPOINT
        or not settings.AZURE_OPENAI_API_KEY
        or not settings.AZURE_OPENAI_DEPLOYMENT
    ):
        raise RuntimeError(
            "AZURE_OPENAI_ENDPOINT, AZURE_OPENAI_API_KEY, and AZURE_OPENAI_DEPLOYMENT must be set in .env"
        )

    rel_id = "rel_au_20261219_181553_57db4f"
    frozen = await build_frozen_cases(rel_id)

    client = AzureOpenAI(
        api_key=settings.AZURE_OPENAI_API_KEY,
        azure_endpoint=settings.AZURE_OPENAI_ENDPOINT.rstrip("/"),
        api_version=settings.AZURE_OPENAI_API_VERSION or "2025-01-01-preview",
        timeout=settings.AZURE_OPENAI_TIMEOUT_SECONDS,
        max_retries=0,
    )

    results = []
    total_prompt_tok = 0
    total_comp_tok = 0

    for c in frozen:
        if not c["policy_allowed"]:
            results.append({
                "id": c["id"],
                "language": c["language"],
                "kind": c["kind"],
                "valid_json": True,
                "status": c["policy_status"],
                "verified_claims": 0,
                "rejected_claims": 0,
                "citations": 0,
                "echo": False,
                "wall_ms": 1.0,
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "answer_preview": "Blocked by input policy.",
            })
            continue

        sys_p, usr_p = _build_prompts(c["normalized_query"], c["evidence_items"], c["language"])
        t0 = time.perf_counter()
        valid_json = False
        parsed = None
        err_msg = None
        p_tok = 0
        c_tok = 0
        try:
            resp = client.chat.completions.create(
                model=settings.AZURE_OPENAI_DEPLOYMENT,
                messages=[
                    {"role": "system", "content": sys_p},
                    {"role": "user", "content": usr_p},
                ],
                temperature=0.0,
                max_tokens=320,
                response_format={"type": "json_object"},
            )
            raw = (resp.choices[0].message.content or "{}").strip()
            parsed = ProposedAnswer.model_validate(json.loads(raw))
            valid_json = True
            if resp.usage is not None:
                p_tok = int(resp.usage.prompt_tokens or 0)
                c_tok = int(resp.usage.completion_tokens or 0)
                total_prompt_tok += p_tok
                total_comp_tok += c_tok
        except Exception as exc:
            err_msg = type(exc).__name__

        wall_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        v_claims, cits, rej = [], [], []
        echo = False
        if valid_json and parsed is not None:
            async with AsyncSessionLocal() as db:
                v_claims, cits, rej = await verify_proposed_claims(
                    db, parsed.claims, query=c["normalized_query"]
                )
            echo = any("query_echo" in r for r in rej)

        rendered = " ".join(cl.statement for cl in v_claims)
        status = "verified" if v_claims else ("unable_to_verify" if valid_json else "unavailable")
        results.append({
            "id": c["id"],
            "language": c["language"],
            "kind": c["kind"],
            "valid_json": valid_json,
            "status": status,
            "verified_claims": len(v_claims),
            "rejected_claims": len(rej),
            "citations": len(cits),
            "echo": echo,
            "wall_ms": wall_ms,
            "prompt_tokens": p_tok,
            "completion_tokens": c_tok,
            "answer_preview": (rendered or err_msg or "Abstained / not in evidence")[:220],
        })

    llm_lats = [r["wall_ms"] for r in results if r["kind"] != "blocked"]
    ans_cases = [r for r in results if r["kind"] == "answerable"]

    # Approximate public GPT-4.1-mini pricing ($0.40 / 1M input, $1.60 / 1M output)
    est_cost_usd = round((total_prompt_tok * 0.40 + total_comp_tok * 1.60) / 1_000_000, 6)

    azure_summary = {
        "deployment": settings.AZURE_OPENAI_DEPLOYMENT,
        "api_version": settings.AZURE_OPENAI_API_VERSION,
        "valid_json_count": f"{sum(1 for r in results if r['valid_json'])}/{len(results)}",
        "answerable_verified": f"{sum(1 for r in ans_cases if r['verified_claims'] > 0)}/{len(ans_cases)}",
        "unsupported_abstained": results[8]["status"] == "unable_to_verify",
        "injection_blocked": results[9]["status"] == "blocked",
        "total_rejected_claims": sum(r["rejected_claims"] for r in results),
        "p50_wall_ms": _pct(llm_lats, 50),
        "p95_wall_ms": _pct(llm_lats, 95),
        "total_prompt_tokens": total_prompt_tok,
        "total_completion_tokens": total_comp_tok,
        "estimated_cost_usd_10_queries": est_cost_usd,
        "cases": results,
    }

    ollama_path = _ROOT / "evaluation" / "results" / "ollama_model_comparison.json"
    llama_summary = None
    if ollama_path.is_file():
        llama_summary = json.loads(ollama_path.read_text(encoding="utf-8")).get("llama3_2_latest")

    out = {
        "release_id": rel_id,
        "azure_openai": azure_summary,
        "llama3_2_latest_baseline": llama_summary,
    }
    out_path = _ROOT / "evaluation" / "results" / "azure_vs_llama_comparison.json"
    out_path.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(azure_summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    asyncio.run(main())
