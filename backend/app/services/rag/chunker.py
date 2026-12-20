"""
Sentence/paragraph-aware text chunker with overlap for Hybrid RAG ingestion.
"""



def chunk_text(
    text: str,
    chunk_size: int = 500,
    overlap: int = 80,
) -> list[str]:
    """
    Split *text* into overlapping word-bounded chunks (~chunk_size chars).
    """
    cleaned = " ".join(text.split())
    if not cleaned:
        return []
    if len(cleaned) <= chunk_size:
        return [cleaned]

    words = cleaned.split(" ")
    chunks: list[str] = []
    current: list[str] = []
    current_len = 0

    for word in words:
        wlen = len(word) + (1 if current else 0)
        if current and current_len + wlen > chunk_size:
            chunks.append(" ".join(current))
            # Keep trailing words for overlap
            overlap_words: list[str] = []
            ov_len = 0
            for prev in reversed(current):
                if ov_len + len(prev) + 1 > overlap:
                    break
                overlap_words.insert(0, prev)
                ov_len += len(prev) + 1
            current = overlap_words
            current_len = sum(len(w) for w in current) + max(0, len(current) - 1)

        current.append(word)
        current_len += wlen

    if current:
        chunks.append(" ".join(current))
    return chunks
