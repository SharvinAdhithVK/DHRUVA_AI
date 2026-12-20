"""
Artifact storage adapter: LocalArtifactStore (dev/test) and S3ArtifactStore stub (AWS direct phase).
"""

import hashlib
from pathlib import Path
from typing import Protocol


class ArtifactStore(Protocol):
    def save(self, source_id: str, ext: str, content: bytes) -> str: ...
    def load(self, uri: str) -> bytes: ...


class LocalArtifactStore:
    """Stores raw crawled HTML/PDF artifacts under a git-ignored local directory."""

    def __init__(self, base_dir: str | Path = "./data/artifacts") -> None:
        self.base_dir = Path(base_dir)
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def save(self, source_id: str, ext: str, content: bytes) -> str:
        digest = hashlib.sha256(content).hexdigest()[:12]
        clean_ext = ext if ext.startswith(".") else f".{ext}"
        target = self.base_dir / f"{source_id}_{digest}{clean_ext}"
        target.write_bytes(content)
        return str(target)

    def load(self, uri: str) -> bytes:
        return Path(uri).read_bytes()
