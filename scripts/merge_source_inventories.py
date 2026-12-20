"""
Merge, canonically deduplicate, and classify all AU Bank webpage and document
inventories under data/sources/ into data/sources/merged/.
Preserves source-file provenance without double-counting overlapping files.
"""

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import urlparse

_DHRUVA_ROOT = Path(__file__).resolve().parents[1]
_BACKEND_DIR = _DHRUVA_ROOT / "backend"
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.ingestion.scope import ScopeConfig, ScopeViolationError, canonicalize_url, validate_url_against_scope

SOURCES_DIR = _DHRUVA_ROOT / "data" / "sources"
MERGED_DIR = SOURCES_DIR / "merged"

INVENTORY_FILES = [
    "au_bank_urls.txt",
    "AU_Bank_Additional_Links.txt",
    "AU_Bank_Additional_Knowledge_Links.txt",
    "AU_Bank_Additional_Application_Links.txt",
    "au_bank_document_urls.txt",
    "au_bank_additional_document_urls.txt",
    "au_bank_combined_document_urls.txt",
]

DOC_EXTENSIONS = (".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".csv", ".odt", ".ods", ".rtf")
APP_OR_PORTAL_HINTS = ("/apply", "/netbanking", "/au0101", "/login", "application-form", "account-opening")
TRANSACTION_OR_PAYMENT_HINTS = ("/payment", "/pay-", "bill-pay")


def _is_doc_path(path: str) -> bool:
    return path.lower().endswith(DOC_EXTENSIONS)


def main() -> None:
    scope = ScopeConfig.from_yaml(_DHRUVA_ROOT / "configs" / "approved_scope.yaml")
    MERGED_DIR.mkdir(parents=True, exist_ok=True)

    per_file_counts: dict[str, int] = {}
    url_sources: dict[str, set[str]] = defaultdict(set)
    app_links_set: set[str] = set()

    for fname in INVENTORY_FILES:
        fpath = SOURCES_DIR / fname
        if not fpath.is_file():
            per_file_counts[fname] = 0
            continue
        lines = [l.strip() for l in fpath.read_text(encoding="utf-8-sig").splitlines() if l.strip()]
        per_file_counts[fname] = len(lines)
        for raw in lines:
            canon = canonicalize_url(raw, scope.significant_query_params)
            url_sources[canon].add(fname)
            if fname == "AU_Bank_Additional_Application_Links.txt":
                app_links_set.add(canon)

    all_unique = sorted(url_sources.keys())
    approved_knowledge: list[str] = []
    approved_docs: list[str] = []
    official_routes: list[str] = []
    pending_approval: list[str] = []
    excluded: list[str] = []

    hosts = Counter()
    ext_counts = Counter()
    category_counts = Counter()

    for url in all_unique:
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
        path = parsed.path or "/"
        hosts[host] += 1
        is_doc = _is_doc_path(path)
        if is_doc:
            ext = "." + path.rsplit(".", 1)[-1].lower()
            ext_counts[ext] += 1

        # 1. External / non-HTTPS / unauthorized host
        if parsed.scheme != "https" or host not in scope.allowed_hosts:
            excluded.append(url)
            category_counts["external_or_unauthorized_host"] += 1
            continue

        # 2. Application portals, login, or transaction/payment endpoints
        low_path = path.lower()
        if any(h in low_path for h in TRANSACTION_OR_PAYMENT_HINTS):
            excluded.append(url)
            category_counts["transaction_or_payment_endpoint"] += 1
            continue

        if url in app_links_set or any(low_path.startswith(p) for p in ("/apply", "/login", "/netbanking", "/au0101")):
            official_routes.append(url)
            category_counts["official_route_candidate_portal"] += 1
            continue

        # 3. Validate against configs/approved_scope.yaml
        try:
            validate_url_against_scope(url, scope, check_dns=False)
            if is_doc:
                approved_docs.append(url)
                category_counts["approved_document"] += 1
            else:
                approved_knowledge.append(url)
                category_counts["approved_knowledge_webpage"] += 1
        except ScopeViolationError as exc:
            msg = str(exc)
            if "excluded prefix" in msg:
                excluded.append(url)
                category_counts["excluded_prefix"] += 1
            else:
                pending_approval.append(url)
                category_counts["pending_scope_approval_doc" if is_doc else "pending_scope_approval_webpage"] += 1

    (MERGED_DIR / "all_unique_urls.txt").write_text("\n".join(all_unique) + "\n", encoding="utf-8")
    (MERGED_DIR / "approved_knowledge_urls.txt").write_text("\n".join(approved_knowledge) + "\n", encoding="utf-8")
    (MERGED_DIR / "approved_document_urls.txt").write_text("\n".join(approved_docs) + "\n", encoding="utf-8")
    (MERGED_DIR / "official_route_candidates.txt").write_text("\n".join(official_routes) + "\n", encoding="utf-8")
    (MERGED_DIR / "pending_approval_urls.txt").write_text("\n".join(pending_approval) + "\n", encoding="utf-8")
    (MERGED_DIR / "excluded_urls.txt").write_text("\n".join(excluded) + "\n", encoding="utf-8")

    raw_total = sum(per_file_counts.values())
    report = {
        "per_file_raw_line_counts": per_file_counts,
        "raw_total_across_files": raw_total,
        "unique_urls_after_dedup": len(all_unique),
        "duplicates_removed": raw_total - len(all_unique),
        "classification_counts": {
            "approved_knowledge_urls": len(approved_knowledge),
            "approved_document_urls": len(approved_docs),
            "official_route_candidates": len(official_routes),
            "pending_approval_urls": len(pending_approval),
            "excluded_urls": len(excluded),
        },
        "category_breakdown": dict(category_counts),
        "hosts": dict(hosts),
        "document_extensions": dict(ext_counts),
    }
    (MERGED_DIR / "inventory_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
