"""
Heading-aware, table-preserving ~500-token chunker with 75-token overlap (PDF p. 11, HB §06).
Generates deterministic evidence/chunk IDs from source_version + content_hash + anchor + index.
Uses tiktoken cl100k_base when cached/available, with an offline word-token fallback.
"""

import hashlib
from dataclasses import dataclass

_ENC = None
_ENC_CHECKED = False


def _get_encoder():
    global _ENC, _ENC_CHECKED
    if not _ENC_CHECKED:
        _ENC_CHECKED = True
        try:
            import tiktoken

            _ENC = tiktoken.get_encoding("cl100k_base")
        except Exception:
            _ENC = None
    return _ENC


def _encode(text: str) -> list:
    enc = _get_encoder()
    if enc is not None:
        return enc.encode(text)
    return text.split()


def _decode(tokens: list) -> str:
    enc = _get_encoder()
    if enc is not None:
        return enc.decode(tokens)
    return " ".join(tokens)


@dataclass
class ChunkRecord:
    chunk_id: str
    section_or_page: str
    chunk_index: int
    text: str
    token_count: int


def make_stable_chunk_id(
    source_id: str,
    content_hash: str,
    section_anchor: str,
    chunk_index: int,
) -> str:
    raw = f"{source_id}|{content_hash[:12]}|{section_anchor}|{chunk_index}"
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]
    return f"chk_{digest}"


def chunk_sections(
    source_id: str,
    content_hash: str,
    sections: list,
    max_tokens: int = 500,
    overlap_tokens: int = 75,
) -> list[ChunkRecord]:
    """
    Chunk extracted sections around max_tokens with overlap_tokens.
    Tables are kept as atomic blocks whenever <= max_tokens.
    """
    chunks: list[ChunkRecord] = []
    idx = 0
    buf_tokens: list = []
    buf_anchor = "top"
    buf_heading = ""

    def _flush() -> None:
        nonlocal idx, buf_tokens
        if not buf_tokens:
            return
        text = _decode(buf_tokens).strip()
        if text:
            chunks.append(
                ChunkRecord(
                    chunk_id=make_stable_chunk_id(source_id, content_hash, buf_anchor, idx),
                    section_or_page=f"{buf_heading}#{buf_anchor}".strip("#"),
                    chunk_index=idx,
                    text=text,
                    token_count=len(buf_tokens),
                )
            )
            idx += 1
        buf_tokens = buf_tokens[-overlap_tokens:] if overlap_tokens > 0 else []

    for sec in sections:
        sec_text = f"[{sec.heading}]\n{sec.text}" if sec.heading else sec.text
        toks = _encode(sec_text)

        if sec.is_table and len(toks) <= max_tokens:
            if buf_tokens:
                _flush()
                buf_tokens = []
            chunks.append(
                ChunkRecord(
                    chunk_id=make_stable_chunk_id(source_id, content_hash, sec.anchor, idx),
                    section_or_page=f"{sec.heading}#{sec.anchor}".strip("#"),
                    chunk_index=idx,
                    text=sec_text,
                    token_count=len(toks),
                )
            )
            idx += 1
            continue

        if not buf_tokens:
            buf_anchor = sec.anchor
            buf_heading = sec.heading

        pos = 0
        while pos < len(toks):
            space = max_tokens - len(buf_tokens)
            if space <= 0:
                _flush()
                buf_anchor = sec.anchor
                buf_heading = sec.heading
                space = max_tokens - len(buf_tokens)
            take = toks[pos : pos + space]
            buf_tokens.extend(take)
            pos += len(take)
            if len(buf_tokens) >= max_tokens:
                _flush()
                buf_anchor = sec.anchor
                buf_heading = sec.heading

    if buf_tokens:
        text = _decode(buf_tokens).strip()
        if text and (not chunks or text != chunks[-1].text):
            chunks.append(
                ChunkRecord(
                    chunk_id=make_stable_chunk_id(source_id, content_hash, buf_anchor, idx),
                    section_or_page=f"{buf_heading}#{buf_anchor}".strip("#"),
                    chunk_index=idx,
                    text=text,
                    token_count=len(buf_tokens),
                )
            )

    return chunks
