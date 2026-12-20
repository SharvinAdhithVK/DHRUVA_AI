"""
Public discovery endpoints (HB §10):
  POST /api/v1/search
  POST /api/v1/chat
All replies pass through policy guard, guided journeys, query planner, active release pinning,
version-aware cache, tool-less structured claim proposal, Banking Trust Gate, and output privacy scan.
"""

import json
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.budget_ledger import BudgetExceededError, budget_ledger
from app.core.config import settings
from app.core.database import get_db
from app.db.models import (
    ActiveRelease,
    BankingFact,
    DocumentVersion,
    GapAggregate,
    PublicSession,
    Release,
    ReleaseMember,
    WorkerJob,
)
from app.policy.guard import POLICY_VERSION, evaluate_input_policy, guided_fallback_for_intent, load_official_route
from app.providers.llm_structured import ProposedAnswer, ProposedClaim, propose_structured_claims
from app.retrieval.evidence_selector import score_facts_lexically, select_evidence_for_query
from app.retrieval.planner import build_query_plan
from app.retrieval.router import classify_query_route, get_greeting_answer, is_standalone_greeting
from app.services.cache_service import cache_service
from app.services.worker_queue import (
    cancel_worker_job,
    enqueue_and_wait,
    expire_stale_leases,
    is_any_worker_online,
)
from app.trust.translator import translate_and_verify_claims
from app.trust.verifier import (
    DiscoveryResponse,
    revalidate_cached_response,
    scan_output_for_secrets,
    verify_proposed_claims,
)

router = APIRouter(prefix="/api/v1", tags=["discovery"])


class DiscoveryRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=2000)
    language: str = Field("en", max_length=16)


async def _require_public_session(db: AsyncSession, token: str | None) -> PublicSession:
    if not token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing X-Dhruva-Session token.")
    sess = (
        await db.execute(select(PublicSession).where(PublicSession.session_token == token))
    ).scalar_one_or_none()
    if sess is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired session.")
    exp = sess.expires_at if sess.expires_at.tzinfo else sess.expires_at.replace(tzinfo=UTC)
    if exp < datetime.now(tz=UTC):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session expired.")
    return sess


async def _record_gap(db: AsyncSession, language: str, category: str, reason_code: str) -> None:
    bucket = datetime.now(tz=UTC).strftime("%Y-%m-%d")
    existing = (
        await db.execute(
            select(GapAggregate).where(
                GapAggregate.bucket_date == bucket,
                GapAggregate.language == language,
                GapAggregate.category == category,
                GapAggregate.reason_code == reason_code,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        existing.hit_count += 1
    else:
        db.add(
            GapAggregate(
                bucket_date=bucket,
                language=language,
                category=category,
                reason_code=reason_code,
                hit_count=1,
            )
        )
    await db.flush()


def _fact_to_evidence_item(f: BankingFact) -> dict:
    """Build an LLM-ready evidence item containing actual banking excerpt text."""
    excerpt = (f.exact_excerpt or "").strip()[:450]
    has_struct = bool(
        f.normalized_value
        and f.normalized_value != f.field_name
        and f.normalized_value != f.product_variant
        and len(f.normalized_value) <= 60
    )
    if has_struct:
        stmt = f"{f.product_variant} — {f.field_name}: {f.normalized_value} {f.unit} {f.periodicity}".strip()
    else:
        stmt = excerpt or f"{f.product_variant} — {f.field_name}".strip()
    return {
        "evidence_id": f.evidence_id,
        "source_id": f.source_id,
        "statement": stmt,
        "excerpt": excerpt or stmt,
        "product_variant": f.product_variant,
        "numeric_value": f.normalized_value,
        "unit": f.unit or None,
        "periodicity": f.periodicity or None,
    }


async def _run_discovery_pipeline(
    payload: DiscoveryRequest,
    db: AsyncSession,
    session_token: str | None,
) -> DiscoveryResponse:
    sess = await _require_public_session(db, session_token)
    plan = build_query_plan(payload.query, last_product=sess.last_product)
    lang = payload.language or plan.detected_language

    # 1. Input policy, PII/credential/injection guard, and guided journey routing
    decision = evaluate_input_policy(plan.normalized_query)
    if not decision.allowed:
        route = load_official_route(decision.route_id) if decision.route_id else None
        if decision.status == "official_route":
            return DiscoveryResponse(
                status="official_route",
                answer=decision.reason,
                language=lang,
                official_route=route,
            )
        if decision.status == "clarify":
            return DiscoveryResponse(
                status="clarify",
                answer=decision.reason,
                language=lang,
                official_route=route,
            )
        return DiscoveryResponse(status="blocked", answer=decision.reason, language=lang)

    # 1b. Fast deterministic greeting path (no LLM/rerank needed)
    if is_standalone_greeting(plan.normalized_query):
        return DiscoveryResponse(
            status="verified",
            answer=get_greeting_answer(lang),
            language=lang,
            provider_mode=settings.MODEL_PROVIDER,
            is_mock_fixture=(settings.MODEL_PROVIDER == "mock"),
            route_used="fast_deterministic",
        )

    # 2. Pin active validated release (fail closed if none or synthetic in demo mode)
    active_ptr = (await db.execute(select(ActiveRelease).limit(1))).scalar_one_or_none()
    if active_ptr is None:
        return DiscoveryResponse(
            status="unavailable",
            answer="No active validated knowledge release is currently available.",
            language=lang,
        )

    release = (
        await db.execute(select(Release).where(Release.release_id == active_ptr.release_id))
    ).scalar_one_or_none()
    if release is None or (settings.APP_ENV == "demo" and release.is_synthetic_test):
        return DiscoveryResponse(
            status="unavailable",
            answer="Active knowledge release is unavailable for this environment.",
            language=lang,
        )

    # 3. Version-aware cache lookup (only for standalone queries on non-synthetic releases)
    is_standalone = sess.last_product is None and len(plan.subqueries) == 1 and not release.is_synthetic_test
    cache_key = (
        cache_service.make_versioned_key(
            release.release_id,
            POLICY_VERSION,
            lang,
            settings.MODEL_ID,
            plan.normalized_query,
        )
        if is_standalone
        else None
    )
    if cache_key:
        cached = await cache_service.get_json(cache_key)
        if cached is not None:
            cached_resp = DiscoveryResponse.model_validate(cached)
            if await revalidate_cached_response(db, cached_resp, release.release_id):
                cached_resp.cache_hit = True
                cached_resp.route_used = "fast_deterministic_cache"
                return cached_resp
            await cache_service.delete(cache_key)

    # 4. Budget reservation & concurrency gate
    try:
        budget_ledger.reserve(0.001 if settings.MODEL_PROVIDER != "mock" else 0.0)
    except BudgetExceededError:
        return DiscoveryResponse(
            status="unavailable",
            answer="Service budget limit reached. Please try again later.",
            language=lang,
            release_id=release.release_id,
        )

    # 5. Retrieve approved facts belonging to the pinned release
    async with budget_ledger.semaphore:
        stmt = (
            select(BankingFact)
            .join(ReleaseMember, ReleaseMember.source_id == BankingFact.source_id)
            .where(
                ReleaseMember.release_id == release.release_id,
                BankingFact.review_verdict == "approved",
            )
        )
        facts = list((await db.execute(stmt)).scalars().all())
        doc_rows = (
            await db.execute(
                select(DocumentVersion.source_id, DocumentVersion.canonical_url)
                .join(ReleaseMember, ReleaseMember.source_id == DocumentVersion.source_id)
                .where(ReleaseMember.release_id == release.release_id)
            )
        ).all()
        url_by_source = {sid: url for sid, url in doc_rows}

        matched = score_facts_lexically(plan.normalized_query, facts)
        if not matched:
            if lang == "hi" or any(ord(ch) > 127 for ch in plan.normalized_query):
                matched = facts[:8]
            else:
                await _record_gap(db, lang, plan.intent, "no_matching_evidence")
                return DiscoveryResponse(
                    status="unable_to_verify",
                    answer="I could not find verified information in the approved knowledge base for this question.",
                    language=lang,
                    release_id=release.release_id,
                )

        route_decision = classify_query_route(
            plan,
            matched,
            is_followup=(sess.last_product is not None),
            language=lang,
        )
        if route_decision.route == "fast_deterministic" and lang == "hi" and any(ord(ch) > 127 for ch in plan.normalized_query):
            from app.retrieval.router import RoutingDecision
            route_decision = RoutingDecision(route="standard_hybrid", reason="hindi_multilingual_fallback")
        evidence_items = select_evidence_for_query(
            plan.normalized_query,
            facts,
            release.release_id,
            route=route_decision.route,
            use_local_hybrid=(settings.MODEL_PROVIDER != "remote_worker"),
            use_real_model=(settings.MODEL_PROVIDER != "mock"),
            url_by_source=url_by_source,
        )
        try:
            if route_decision.route == "fast_deterministic" and not release.is_synthetic_test:
                f0 = matched[0]
                proposed_ans = ProposedAnswer(
                    claims=[
                        ProposedClaim(
                            claim_id="c1",
                            statement=evidence_items[0]["statement"],
                            evidence_ids=[f0.evidence_id],
                            product_variant=f0.product_variant,
                            numeric_value=f0.normalized_value,
                            unit=f0.unit or None,
                            periodicity=f0.periodicity or None,
                        )
                    ]
                )
            elif settings.MODEL_PROVIDER == "remote_worker":
                if not await is_any_worker_online(db):
                    return DiscoveryResponse(
                        status="unavailable",
                        answer="Local inference worker is currently offline. Please try again shortly.",
                        language=lang,
                        release_id=release.release_id,
                    )
                job = await enqueue_and_wait(
                    db=db,
                    job_type="discovery",
                    release_id=release.release_id,
                    payload={
                        "query": plan.normalized_query,
                        "subqueries": plan.subqueries,
                        "language": lang,
                        "route": route_decision.route,
                        "evidence_items": evidence_items,
                    },
                )
                if job.status != "completed" or not job.result_json:
                    return DiscoveryResponse(
                        status="unavailable",
                        answer="Inference worker did not complete the request in time.",
                        language=lang,
                        release_id=release.release_id,
                    )
                proposed_ans = ProposedAnswer.model_validate(json.loads(job.result_json))
            else:
                proposed_ans = propose_structured_claims(
                    plan.normalized_query, evidence_items, language=lang, intent=plan.question_type
                )
        except Exception:
            return DiscoveryResponse(
                status="unavailable",
                answer="Verification provider temporarily unavailable.",
                language=lang,
                release_id=release.release_id,
            )

        verified_claims, citations, rejected_reasons = await verify_proposed_claims(
            db,
            proposed_ans.claims,
            query=plan.normalized_query,
            original_query=plan.original_query,
            intent=plan.question_type,
        )
        if not verified_claims:
            await _record_gap(db, lang, plan.intent, "trust_gate_rejected")
            if plan.intent in ("account_opening", "troubleshooting") and not proposed_ans.claims:
                fb_msg, fb_route = guided_fallback_for_intent(plan.intent, lang)
                if fb_route is not None:
                    return DiscoveryResponse(
                        status="official_route",
                        answer=fb_msg,
                        language=lang,
                        release_id=release.release_id,
                        official_route=fb_route,
                    )
            fb_route = None
            if plan.intent in ("account_opening", "eligibility", "charges", "troubleshooting"):
                fb_msg, fb_route = guided_fallback_for_intent(plan.intent, lang)
            else:
                fb_msg = (
                    "The currently indexed AU Bank documents do not contain verified details to answer this question."
                    if rejected_reasons or not proposed_ans.claims
                    else "Available evidence failed freshness, revocation, or verification checks."
                )
            return DiscoveryResponse(
                status="unable_to_verify",
                answer=fb_msg,
                language=lang,
                release_id=release.release_id,
                official_route=fb_route,
            )

        output_claims = verified_claims
        lang_note = None
        if lang in ("hi", "hinglish"):
            output_claims, _, lang_note = translate_and_verify_claims(verified_claims, lang)

        rendered = " ".join(f"{c.statement} [{', '.join(c.evidence_ids)}]." for c in output_claims)
        if lang_note:
            rendered = f"{rendered} {lang_note}"
        if not scan_output_for_secrets(rendered):
            return DiscoveryResponse(
                status="blocked",
                answer="Response withheld by output privacy gate.",
                language=lang,
                release_id=release.release_id,
                provider_mode=settings.MODEL_PROVIDER,
                is_mock_fixture=(settings.MODEL_PROVIDER == "mock"),
            )

        comparison_table = []
        if plan.intent == "comparison":
            verified_ids = {cid for c in verified_claims for cid in c.evidence_ids}
            for f in matched:
                if f.evidence_id in verified_ids:
                    comparison_table.append(
                        {
                            "product_variant": f.product_variant,
                            "field": f.field_name,
                            "value": f"{f.normalized_value} {f.unit} {f.periodicity}".strip(),
                            "evidence_id": f.evidence_id,
                        }
                    )

        sess.last_product = matched[0].product_variant
        await db.flush()
        if session_token:
            await cache_service.set_json(
                f"dhruva:sess:{session_token}",
                {"last_product": sess.last_product, "language": lang},
                ttl=settings.SESSION_TTL_SECONDS,
            )

        is_mock = settings.MODEL_PROVIDER == "mock"
        final_answer = f"[MOCK FIXTURE] {rendered}" if is_mock else rendered
        resp = DiscoveryResponse(
            status="verified",
            answer=final_answer,
            language=lang,
            release_id=release.release_id,
            provider_mode="mock_fixture" if is_mock else settings.MODEL_PROVIDER,
            is_mock_fixture=is_mock,
            claims=output_claims,
            citations=citations,
            comparison_table=comparison_table,
            route_used=route_decision.route,
        )
        if cache_key and not is_mock:
            await cache_service.set_json(cache_key, resp.model_dump(mode="json"))
        return resp


@router.post("/search", response_model=DiscoveryResponse)
async def search_discovery(
    payload: DiscoveryRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
    x_dhruva_session: Annotated[str | None, Header(alias="X-Dhruva-Session")] = None,
) -> DiscoveryResponse:
    return await _run_discovery_pipeline(payload, db, x_dhruva_session)


@router.post("/chat", response_model=DiscoveryResponse)
async def chat_discovery(
    payload: DiscoveryRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
    x_dhruva_session: Annotated[str | None, Header(alias="X-Dhruva-Session")] = None,
) -> DiscoveryResponse:
    return await _run_discovery_pipeline(payload, db, x_dhruva_session)


class AsyncDiscoveryJobResponse(BaseModel):
    job_id: str | None = None
    job_status: str  # queued | leased | completed | failed | expired | immediate
    progress_stage: str | None = None  # understanding | finding | checking
    progress_label: str | None = None
    result: DiscoveryResponse | None = None


_STAGE_LABELS = {
    "pending": ("understanding", "Understanding your question"),
    "leased": ("finding", "Finding relevant information"),
    "verifying": ("checking", "Checking the answer"),
}


@router.post("/discovery/jobs", response_model=AsyncDiscoveryJobResponse)
async def submit_discovery_job(
    payload: DiscoveryRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
    x_dhruva_session: Annotated[str | None, Header(alias="X-Dhruva-Session")] = None,
) -> AsyncDiscoveryJobResponse:
    """
    Non-blocking discovery job submission for long-running Alternative B inference.
    Enforces session ownership, input policy, active release, worker availability, and max queue size.
    """
    if settings.MODEL_PROVIDER != "remote_worker":
        imm = await _run_discovery_pipeline(payload, db, x_dhruva_session)
        return AsyncDiscoveryJobResponse(job_status="immediate", result=imm)

    sess = await _require_public_session(db, x_dhruva_session)
    plan = build_query_plan(payload.query, last_product=sess.last_product)
    lang = payload.language or plan.detected_language

    decision = evaluate_input_policy(plan.normalized_query)
    if not decision.allowed:
        route = load_official_route(decision.route_id) if decision.route_id else None
        st = decision.status if decision.status in ("official_route", "clarify") else "blocked"
        return AsyncDiscoveryJobResponse(
            job_status="immediate",
            result=DiscoveryResponse(status=st, answer=decision.reason, language=lang, official_route=route, route_used="fast_deterministic"),
        )

    if is_standalone_greeting(plan.normalized_query):
        return AsyncDiscoveryJobResponse(
            job_status="immediate",
            result=DiscoveryResponse(
                status="verified",
                answer=get_greeting_answer(lang),
                language=lang,
                provider_mode=settings.MODEL_PROVIDER,
                is_mock_fixture=False,
                route_used="fast_deterministic",
            ),
        )

    active_ptr = (await db.execute(select(ActiveRelease).limit(1))).scalar_one_or_none()
    if active_ptr is None:
        return AsyncDiscoveryJobResponse(
            job_status="immediate",
            result=DiscoveryResponse(status="unavailable", answer="No active validated knowledge release is currently available.", language=lang),
        )
    release = (await db.execute(select(Release).where(Release.release_id == active_ptr.release_id))).scalar_one_or_none()
    if release is None or (settings.APP_ENV == "demo" and release.is_synthetic_test):
        return AsyncDiscoveryJobResponse(
            job_status="immediate",
            result=DiscoveryResponse(status="unavailable", answer="Active knowledge release is unavailable for this environment.", language=lang),
        )

    is_standalone = sess.last_product is None and len(plan.subqueries) == 1 and not release.is_synthetic_test
    cache_key = (
        cache_service.make_versioned_key(
            release.release_id,
            POLICY_VERSION,
            lang,
            settings.MODEL_ID,
            plan.normalized_query,
        )
        if is_standalone
        else None
    )
    if cache_key:
        cached = await cache_service.get_json(cache_key)
        if cached is not None:
            cached_resp = DiscoveryResponse.model_validate(cached)
            if await revalidate_cached_response(db, cached_resp, release.release_id):
                cached_resp.cache_hit = True
                cached_resp.route_used = "fast_deterministic_cache"
                return AsyncDiscoveryJobResponse(job_status="immediate", result=cached_resp)
            await cache_service.delete(cache_key)

    facts = list((await db.execute(select(BankingFact).join(ReleaseMember, ReleaseMember.source_id == BankingFact.source_id).where(ReleaseMember.release_id == release.release_id, BankingFact.review_verdict == "approved"))).scalars().all())
    doc_rows = (
        await db.execute(
            select(DocumentVersion.source_id, DocumentVersion.canonical_url)
            .join(ReleaseMember, ReleaseMember.source_id == DocumentVersion.source_id)
            .where(ReleaseMember.release_id == release.release_id)
        )
    ).all()
    url_by_source = {sid: url for sid, url in doc_rows}
    matched = score_facts_lexically(plan.normalized_query, facts)
    if not matched:
        if lang == "hi" or any(ord(ch) > 127 for ch in plan.normalized_query):
            matched = facts[:8]
        else:
            return AsyncDiscoveryJobResponse(
                job_status="immediate",
                result=DiscoveryResponse(status="unable_to_verify", answer="I could not find verified information in the approved knowledge base for this question.", language=lang, release_id=release.release_id),
            )

    route_decision = classify_query_route(
        plan,
        matched,
        is_followup=(sess.last_product is not None),
        language=lang,
    )
    if route_decision.route == "fast_deterministic" and lang == "hi" and any(ord(ch) > 127 for ch in plan.normalized_query):
        from app.retrieval.router import RoutingDecision
        route_decision = RoutingDecision(route="standard_hybrid", reason="hindi_multilingual_fallback")
    if route_decision.route == "fast_deterministic" and not release.is_synthetic_test:
        f0 = matched[0]
        stmt_text = f"{f0.product_variant} — {f0.field_name}: {f0.normalized_value} {f0.unit} {f0.periodicity}".strip()
        proposed_ans = ProposedAnswer(
            claims=[
                ProposedClaim(
                    claim_id="c1",
                    statement=stmt_text,
                    evidence_ids=[f0.evidence_id],
                    product_variant=f0.product_variant,
                    numeric_value=f0.normalized_value,
                    unit=f0.unit or None,
                    periodicity=f0.periodicity or None,
                )
            ]
        )
        verified_claims, citations, _ = await verify_proposed_claims(
            db,
            proposed_ans.claims,
            query=plan.normalized_query,
            original_query=plan.original_query,
            intent=plan.question_type,
        )
        if verified_claims:
            rendered = " ".join(f"{c.statement} [{', '.join(c.evidence_ids)}]." for c in verified_claims)
            if scan_output_for_secrets(rendered):
                sess.last_product = f0.product_variant
                await db.flush()
                fast_resp = DiscoveryResponse(
                    status="verified",
                    answer=rendered,
                    language=lang,
                    release_id=release.release_id,
                    provider_mode=settings.MODEL_PROVIDER,
                    is_mock_fixture=False,
                    claims=output_claims,
                    citations=citations,
                    route_used="fast_deterministic",
                )
                if cache_key:
                    await cache_service.set_json(cache_key, fast_resp.model_dump(mode="json"))
                return AsyncDiscoveryJobResponse(job_status="immediate", result=fast_resp)

    if not await is_any_worker_online(db):
        return AsyncDiscoveryJobResponse(
            job_status="immediate",
            result=DiscoveryResponse(status="unavailable", answer="Local inference worker is currently offline. Please try again shortly.", language=lang, release_id=release.release_id),
        )

    await expire_stale_leases(db)
    pending_cnt = int((await db.execute(select(func.count(WorkerJob.job_id)).where(WorkerJob.status.in_(["pending", "leased"])))).scalar() or 0)
    if pending_cnt >= settings.MAX_PENDING_WORKER_JOBS:
        return AsyncDiscoveryJobResponse(
            job_status="immediate",
            result=DiscoveryResponse(status="unavailable", answer="Inference queue is currently busy. Please retry in a few seconds.", language=lang, release_id=release.release_id),
        )

    import secrets as _sec
    job_id = f"wjob_{_sec.token_urlsafe(12)}"
    evidence_items = select_evidence_for_query(
        plan.normalized_query,
        facts,
        release.release_id,
        route=route_decision.route,
        use_local_hybrid=False,
        use_real_model=False,
        url_by_source=url_by_source,
    )
    db.add(
        WorkerJob(
            job_id=job_id,
            job_type="discovery",
            release_id=release.release_id,
            status="pending",
            payload_json=json.dumps({
                "query": plan.normalized_query,
                "original_query": plan.original_query,
                "subqueries": plan.subqueries,
                "language": lang,
                "intent": plan.intent,
                "question_type": plan.question_type,
                "route": route_decision.route,
                "cache_key": cache_key,
                "owner_session_token": sess.session_token,
                "evidence_items": evidence_items,
            }),
            max_attempts=settings.WORKER_MAX_RETRIES,
        )
    )
    await db.flush()
    st_code, st_label = _STAGE_LABELS["pending"]
    return AsyncDiscoveryJobResponse(
        job_id=job_id,
        job_status="queued",
        progress_stage=st_code,
        progress_label=st_label,
    )


@router.get("/discovery/jobs/{job_id}", response_model=AsyncDiscoveryJobResponse)
async def poll_discovery_job(
    job_id: str,
    db: Annotated[AsyncSession, Depends(get_db)],
    x_dhruva_session: Annotated[str | None, Header(alias="X-Dhruva-Session")] = None,
) -> AsyncDiscoveryJobResponse:
    """Poll status of an async discovery job; verifies session ownership and runs Trust Gate on completion."""
    sess = await _require_public_session(db, x_dhruva_session)
    job = (await db.execute(select(WorkerJob).where(WorkerJob.job_id == job_id))).scalar_one_or_none()
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Discovery job not found.")

    job_payload = json.loads(job.payload_json)
    if job_payload.get("owner_session_token") != sess.session_token:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Session does not own this job.")

    if job.status in ("pending", "leased"):
        await expire_stale_leases(db)
        st_code, st_label = _STAGE_LABELS.get(job.status, _STAGE_LABELS["pending"])
        return AsyncDiscoveryJobResponse(
            job_id=job_id,
            job_status=job.status,
            progress_stage=st_code,
            progress_label=st_label,
        )

    lang = job_payload.get("language", "en")
    if job.status != "completed" or not job.result_json:
        return AsyncDiscoveryJobResponse(
            job_id=job_id,
            job_status=job.status,
            result=DiscoveryResponse(status="unavailable", answer="Inference worker did not complete the request.", language=lang, release_id=job.release_id),
        )

    proposed_ans = ProposedAnswer.model_validate(json.loads(job.result_json))
    verified_claims, citations, rejected_reasons = await verify_proposed_claims(
        db,
        proposed_ans.claims,
        query=job_payload.get("query", ""),
        original_query=job_payload.get("original_query", ""),
        intent=job_payload.get("question_type") or job_payload.get("intent", "info"),
    )
    if not verified_claims:
        intent = job_payload.get("intent", "info")
        if intent in ("account_opening", "troubleshooting") and not proposed_ans.claims:
            fb_msg, fb_route = guided_fallback_for_intent(intent, lang)
            if fb_route is not None:
                return AsyncDiscoveryJobResponse(
                    job_id=job_id,
                    job_status="completed",
                    progress_stage="checking",
                    progress_label="Checking the answer",
                    result=DiscoveryResponse(
                        status="official_route",
                        answer=fb_msg,
                        language=lang,
                        release_id=job.release_id,
                        official_route=fb_route,
                    ),
                )
        fb_route = None
        if intent in ("account_opening", "eligibility", "charges", "troubleshooting"):
            fb_msg, fb_route = guided_fallback_for_intent(intent, lang)
        else:
            fb_msg = "The currently indexed AU Bank documents do not contain verified details to answer this question."
        return AsyncDiscoveryJobResponse(
            job_id=job_id,
            job_status="completed",
            progress_stage="checking",
            progress_label="Checking the answer",
            result=DiscoveryResponse(
                status="unable_to_verify",
                answer=fb_msg,
                language=lang,
                release_id=job.release_id,
                official_route=fb_route,
            ),
        )

    output_claims = verified_claims
    lang_note = None
    if lang in ("hi", "hinglish"):
        output_claims, _, lang_note = translate_and_verify_claims(verified_claims, lang)

    rendered = " ".join(f"{c.statement} [{', '.join(c.evidence_ids)}]." for c in output_claims)
    if lang_note:
        rendered = f"{rendered} {lang_note}"
    if not scan_output_for_secrets(rendered):
        return AsyncDiscoveryJobResponse(
            job_id=job_id,
            job_status="completed",
            result=DiscoveryResponse(status="blocked", answer="Response withheld by output privacy gate.", language=lang, release_id=job.release_id),
        )

    resp = DiscoveryResponse(
        status="verified",
        answer=rendered,
        language=lang,
        release_id=job.release_id,
        provider_mode=settings.MODEL_PROVIDER,
        is_mock_fixture=False,
        claims=output_claims,
        citations=citations,
        route_used=job_payload.get("route", "standard_hybrid"),
    )
    c_key = job_payload.get("cache_key")
    if c_key:
        await cache_service.set_json(c_key, resp.model_dump(mode="json"))

    return AsyncDiscoveryJobResponse(
        job_id=job_id,
        job_status="completed",
        progress_stage="checking",
        progress_label="Checking the answer",
        result=resp,
    )


@router.post("/discovery/jobs/{job_id}/cancel", response_model=AsyncDiscoveryJobResponse)
async def cancel_discovery_job(
    job_id: str,
    db: Annotated[AsyncSession, Depends(get_db)],
    x_dhruva_session: Annotated[str | None, Header(alias="X-Dhruva-Session")] = None,
) -> AsyncDiscoveryJobResponse:
    """Cancel a session-owned pending or leased discovery job."""
    sess = await _require_public_session(db, x_dhruva_session)
    job = (await db.execute(select(WorkerJob).where(WorkerJob.job_id == job_id))).scalar_one_or_none()
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Discovery job not found.")
    job_payload = json.loads(job.payload_json)
    if job_payload.get("owner_session_token") != sess.session_token:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Session does not own this job.")
    updated = await cancel_worker_job(db, job_id)
    return AsyncDiscoveryJobResponse(
        job_id=job_id,
        job_status=(updated.status if updated else "expired"),
    )
