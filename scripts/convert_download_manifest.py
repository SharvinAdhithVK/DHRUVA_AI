"""
Convert downloader's download_manifest.csv into offline_importer.py's manifest.json schema,
preserving provenance (original URL, final verified URL, filename, file_type, sha256,
downloaded_at, authorization_source). Never fabricates timestamps or verification dates.
"""

import csv
import json
from pathlib import Path

_DHRUVA_ROOT = Path(__file__).resolve().parents[1]
OFFLINE_DIR = _DHRUVA_ROOT / "data" / "sources" / "offline"
CSV_PATH = OFFLINE_DIR / "downloaded_pdfs" / "download_manifest.csv"
OUT_JSON = OFFLINE_DIR / "manifest.json"


def main() -> None:
    if not CSV_PATH.is_file():
        raise SystemExit(f"Missing {CSV_PATH}")

    entries = []
    seen_urls = set()
    with CSV_PATH.open("r", encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            if row.get("status") != "downloaded":
                continue
            url = row["url"].strip()
            if url in seen_urls:
                continue
            seen_urls.add(url)
            entries.append(
                {
                    "url": url,
                    "final_url": row.get("final_url", url).strip(),
                    "file": f"downloaded_pdfs/{row['filename'].strip()}",
                    "file_type": "pdf",
                    "sha256": row.get("sha256", "").strip(),
                    "downloaded_at": row.get("downloaded_at", "").strip(),
                    "authorization_source": "configs/approved_scope.yaml (www.au.bank.in/terms-and-conditions)",
                }
            )

    OUT_JSON.write_text(json.dumps(entries, indent=2), encoding="utf-8")
    print(f"Wrote {len(entries)} entries -> {OUT_JSON}")


if __name__ == "__main__":
    main()
