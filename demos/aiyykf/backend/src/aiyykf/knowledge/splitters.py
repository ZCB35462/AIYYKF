"""Document chunking with canonical text offsets (T10)."""

from __future__ import annotations

from dataclasses import dataclass

from .corpus import DocumentMeta


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    doc_id: str
    text: str
    start: int
    end: int
    ordinal: int


def chunk_document(
    doc: DocumentMeta,
    *,
    max_chars: int = 400,
    overlap: int = 40,
) -> list[Chunk]:
    """Split body on paragraph boundaries; keep [start,end) offsets into body."""
    if max_chars <= 0:
        raise ValueError("max_chars must be positive")
    body = doc.body
    if not body:
        return []
    chunks: list[Chunk] = []
    # paragraph starts
    para_starts = [0]
    for i, ch in enumerate(body):
        if ch == "\n" and i + 1 < len(body) and body[i + 1] == "\n":
            para_starts.append(i + 2)

    start = 0
    ordinal = 0
    n = len(body)
    while start < n:
        end = min(start + max_chars, n)
        # prefer break at paragraph or whitespace near end
        if end < n:
            window = body[start:end]
            cut = window.rfind("\n\n")
            if cut < max_chars * 0.5:
                cut = window.rfind("\n")
            if cut < max_chars * 0.5:
                cut = window.rfind("。")
            if cut > 0:
                end = start + cut + 1
        text = body[start:end]
        if text.strip():
            chunks.append(
                Chunk(
                    chunk_id=f"{doc.doc_id}#{ordinal}",
                    doc_id=doc.doc_id,
                    text=text,
                    start=start,
                    end=end,
                    ordinal=ordinal,
                )
            )
            ordinal += 1
        if end >= n:
            break
        next_start = max(start + 1, end - overlap)
        start = next_start
    return chunks
