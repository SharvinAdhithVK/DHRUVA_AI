"""
CLI knowledge ingestion pipeline for DHRUVA AI.
Usage (from DHRUVA_AI/backend/):
    python ../pipelines/ingest_knowledge.py --dir ../data/docs
"""

import argparse
import asyncio
import sys
from pathlib import Path

_BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.core.database import AsyncSessionLocal, Base, engine
from app.services.dhruva_pipeline import dhruva_pipeline
from app.services.ingestion_service import extract_text_from_bytes, ingest_document


async def _ingest_directory(target_dir: Path) -> int:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    dhruva_pipeline.initialize()
    count = 0
    async with AsyncSessionLocal() as db:
        for path in sorted(target_dir.rglob("*")):
            if not path.is_file() or path.suffix.lower() not in {".txt", ".md", ".pdf"}:
                continue
            text, doc_type = extract_text_from_bytes(path.name, path.read_bytes())
            if not text.strip():
                continue
            await ingest_document(
                db=db,
                retriever=dhruva_pipeline.retriever,
                title=path.stem,
                content=text,
                source_path=str(path),
                doc_type=doc_type,
            )
            count += 1
        await db.commit()
    return count


def main() -> None:
    parser = argparse.ArgumentParser(description="Ingest documents into DHRUVA AI Hybrid RAG")
    parser.add_argument("--dir", required=True, help="Directory of .txt, .md, or .pdf files")
    args = parser.parse_args()
    target = Path(args.dir)
    if not target.is_dir():
        raise SystemExit(f"Directory not found: {target}")
    ingested = asyncio.run(_ingest_directory(target))
    print(f"Ingested {ingested} document(s). Total chunks: {dhruva_pipeline.retriever.collection.count()}")


if __name__ == "__main__":
    main()
