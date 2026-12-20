"""
Provider-independent, tool-less structured LLM adapter (HB §09).
Supports switching via config without modifying the core RAG or Trust Gate:
  - mock                : clearly labeled synthetic fixture mode (dev/test only)
  - local_openai_compat : approved lightweight local LLM (e.g., Ollama/llama.cpp OpenAI-compat)
  - approved_chatgpt    : organizer-approved ChatGPT API (direct phase)
  - approved_bedrock    : organizer-approved Amazon Bedrock Converse API (direct phase)
"""

import json
import threading

from pydantic import BaseModel, ConfigDict, Field

from app.core.config import settings
from app.trust.verifier import ProposedClaim

_azure_lock = threading.Lock()
_azure_request_count = 0


class ProposedAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    claims: list[ProposedClaim] = Field(default_factory=list)
    missing_fields: list[str] = Field(default_factory=list)
    clarify_question: str | None = None


def _parse_proposed_answer(raw_json: str) -> ProposedAnswer:
    """
    Parse model JSON into ProposedAnswer, dropping any ungrounded abstention-note
    claims that have empty evidence_ids rather than failing the whole response.
    """
    data = json.loads((raw_json or "{}").strip())
    if isinstance(data, dict) and isinstance(data.get("claims"), list):
        kept = []
        missing = list(data.get("missing_fields") or [])
        for cl in data["claims"]:
            if isinstance(cl, dict) and cl.get("evidence_ids"):
                kept.append(cl)
            elif isinstance(cl, dict) and cl.get("statement"):
                missing.append("partial_evidence_omitted")
        data["claims"] = kept
        data["missing_fields"] = missing
    return ProposedAnswer.model_validate(data)


def _build_prompts(query: str, evidence_items: list[dict], language: str, intent: str = "info") -> tuple[str, str]:
    context_block = "\n".join(
        f"- evidence_id={it['evidence_id']} | product={it.get('product_variant') or 'AU Bank'} | "
        f"section={it.get('section') or 'N/A'} | text={(it.get('excerpt') or it['statement'])[:450]}"
        for it in evidence_items[:4]
    )
    intent_guidance = ""
    if intent in ("account_opening", "account_opening_procedure", "documents_required"):
        intent_guidance = (
            "The user is asking for an account-opening procedure or required KYC documents. "
            "Emit ordered step-by-step claims ONLY if Evidence explicitly states actual opening steps or required documents. "
            "NEVER treat generic Terms & Conditions (e.g. definitions, minor/guardian clauses, or general disclaimers) as a verified account-opening procedure. "
            "If Evidence lacks actual steps/documents, return \"claims\":[] and set \"missing_fields\":[\"not_in_evidence\"]. "
        )
    elif intent == "comparison":
        intent_guidance = (
            "The user is comparing products. Emit concise attribute-by-attribute claims preserving exact product names, amounts, and conditions, "
            "and list any unverified attributes in missing_fields. "
        )

    canonical_lang_rule = (
        "Emit statement strings in clear English matching the Evidence language (a separate verified translation step handles Hindi/Hinglish presentation). "
        if language in ("hi", "hinglish")
        else f"Respond in language '{language}'. "
    )
    sys_prompt = (
        "You are DHRUVA AI, a helpful banking information assistant for AU Small Finance Bank. "
        "Output ONLY a single valid JSON object matching "
        '{"claims":[{"claim_id":"c1","statement":"clear helpful factual sentence","evidence_ids":["..."]}],'
        '"missing_fields":[],"clarify_question":null}. '
        f"{canonical_lang_rule}"
        "Emit 1 to 3 concise, natural, customer-facing claims that directly answer the user's question "
        "using ONLY facts explicitly stated in Evidence (preserve exact product names, amounts, units, steps, conditions, and dates). "
        f"{intent_guidance}"
        "NEVER repeat, echo, or paraphrase the user's question as a claim. "
        "NEVER include internal filenames, hashes (like de27f0a4...), or page tags in statement strings. "
        "Do NOT answer general account-opening questions using incidental clauses about minors, Fincare mergers, or unrelated products. "
        "If Evidence does NOT contain the answer to the user's question, return \"claims\":[] and set \"missing_fields\":[\"not_in_evidence\"]. "
        "Every emitted claim MUST include non-empty evidence_ids copied from Evidence. "
        "Do NOT include unescaped double quotes inside statement strings. Never invent facts, URLs, or evidence_ids."
    )
    user_prompt = f"Evidence:\n{context_block}\n\nUser Question: {query}"
    return sys_prompt, user_prompt


def propose_structured_claims(
    query: str,
    evidence_items: list[dict],
    language: str = "en",
    intent: str = "info",
) -> ProposedAnswer:
    """
    Generate structured ProposedClaim items from retrieved evidence_items.
    Independent claim verification still runs afterwards regardless of provider.
    """
    if not evidence_items:
        return ProposedAnswer(claims=[], missing_fields=["supporting_evidence"])

    provider = settings.MODEL_PROVIDER

    if provider == "mock":
        claims = [
            ProposedClaim(
                claim_id=f"c{idx}",
                statement=it["statement"],
                evidence_ids=[it["evidence_id"]],
                product_variant=it.get("product_variant"),
                numeric_value=it.get("numeric_value"),
                unit=it.get("unit"),
                periodicity=it.get("periodicity"),
            )
            for idx, it in enumerate(evidence_items[:3], start=1)
        ]
        return ProposedAnswer(claims=claims)

    sys_prompt, user_prompt = _build_prompts(query, evidence_items, language, intent=intent)

    if provider in ("local_openai_compat", "approved_chatgpt"):
        from openai import OpenAI

        if provider == "local_openai_compat":
            if not settings.LLM_BASE_URL:
                raise RuntimeError("LLM_BASE_URL is required for local_openai_compat provider.")
            client = OpenAI(
                api_key=settings.LLM_API_KEY or "local-no-key",
                base_url=settings.LLM_BASE_URL.rstrip("/") + "/",
                timeout=75.0,
                max_retries=0,
            )
        else:
            if not settings.LLM_API_KEY or not settings.MODEL_ID:
                raise RuntimeError("LLM_API_KEY and MODEL_ID are required for approved_chatgpt.")
            kwargs: dict = {"api_key": settings.LLM_API_KEY, "timeout": 20.0}
            if settings.LLM_BASE_URL:
                kwargs["base_url"] = settings.LLM_BASE_URL.rstrip("/") + "/"
            client = OpenAI(**kwargs)

        create_kwargs: dict = {
            "model": settings.MODEL_ID,
            "messages": [
                {"role": "system", "content": sys_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": 0.0,
            "max_tokens": 260,
            "response_format": {"type": "json_object"},
        }
        if provider == "local_openai_compat":
            create_kwargs["extra_body"] = {
                "keep_alive": "15m",
                "options": {"num_ctx": 1536, "num_thread": settings.CPU_NUM_THREADS},
            }
        resp = client.chat.completions.create(**create_kwargs)
        raw_json = (resp.choices[0].message.content or "{}").strip()
        return _parse_proposed_answer(raw_json)

    if provider == "approved_azure_openai":
        global _azure_request_count
        if (
            not settings.AZURE_OPENAI_ENDPOINT
            or not settings.AZURE_OPENAI_API_KEY
            or not settings.AZURE_OPENAI_DEPLOYMENT
        ):
            raise RuntimeError(
                "AZURE_OPENAI_ENDPOINT, AZURE_OPENAI_API_KEY, and AZURE_OPENAI_DEPLOYMENT are required."
            )
        with _azure_lock:
            if _azure_request_count >= max(1, settings.AZURE_OPENAI_MAX_REQUESTS):
                raise RuntimeError("AZURE_OPENAI_MAX_REQUESTS budget limit reached.")
            _azure_request_count += 1

        from openai import AzureOpenAI

        client = AzureOpenAI(
            api_key=settings.AZURE_OPENAI_API_KEY,
            azure_endpoint=settings.AZURE_OPENAI_ENDPOINT.rstrip("/"),
            api_version=settings.AZURE_OPENAI_API_VERSION or "2024-10-21",
            timeout=settings.AZURE_OPENAI_TIMEOUT_SECONDS,
            max_retries=0,
        )
        resp = client.chat.completions.create(
            model=settings.AZURE_OPENAI_DEPLOYMENT,
            messages=[
                {"role": "system", "content": sys_prompt},
                {"role": "user", "content": user_prompt},
            ],
            temperature=0.0,
            max_tokens=500,
            response_format={"type": "json_object"},
        )
        raw_json = (resp.choices[0].message.content or "{}").strip()
        return _parse_proposed_answer(raw_json)

    if provider == "approved_bedrock":
        if not settings.AWS_REGION or not settings.BEDROCK_MODEL_ID:
            raise RuntimeError("AWS_REGION and BEDROCK_MODEL_ID are required for approved_bedrock.")
        import boto3

        br = boto3.client("bedrock-runtime", region_name=settings.AWS_REGION)
        resp = br.converse(
            modelId=settings.BEDROCK_MODEL_ID,
            system=[{"text": sys_prompt}],
            messages=[{"role": "user", "content": [{"text": user_prompt}]}],
            inferenceConfig={"temperature": 0.0, "maxTokens": 500},
        )
        raw_json = resp["output"]["message"]["content"][0]["text"].strip()
        return ProposedAnswer.model_validate(json.loads(raw_json))

    raise RuntimeError(f"Unsupported MODEL_PROVIDER: {provider}")
