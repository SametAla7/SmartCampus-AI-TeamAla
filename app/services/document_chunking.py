"""Deterministic heading-aware chunking for extracted institutional text."""

from dataclasses import dataclass

from app.core.config import settings
from app.services.document_extraction import ExtractedSection


@dataclass(frozen=True)
class TextChunk:
    index: int
    section: str
    content: str


def chunk_sections(sections: tuple[ExtractedSection, ...] | list[ExtractedSection]) -> list[TextChunk]:
    target = max(int(settings.RAG_CHUNK_SIZE), 300)
    overlap = max(0, min(int(settings.RAG_CHUNK_OVERLAP), target // 2))
    chunks: list[TextChunk] = []
    for section in sections:
        body = section.texte.strip()
        if not body:
            continue
        prefix = f"Section: {section.titre.strip()}\n"
        body_budget = max(target - len(prefix), 100)
        parts = _split_text(body, body_budget, overlap)
        for part in parts:
            content = prefix + part
            chunks.append(TextChunk(index=len(chunks), section=section.titre, content=content))
    return chunks


def _split_text(value: str, target: int, overlap: int) -> list[str]:
    remaining = value.strip()
    chunks: list[str] = []
    while remaining:
        if len(remaining) <= target:
            chunks.append(remaining)
            break
        boundary = max(remaining.rfind("\n", 0, target), remaining.rfind(". ", 0, target))
        if boundary < int(target * 0.55):
            boundary = target
        elif remaining[boundary:boundary + 1] == ".":
            boundary += 1
        piece = remaining[:boundary].strip()
        if not piece:
            piece = remaining[:target]
            boundary = len(piece)
        chunks.append(piece)
        next_start = max(boundary - overlap, 1)
        remaining = remaining[next_start:].strip()
        # A small overlap can land repeatedly before the chosen boundary; enforce progress.
        if len(remaining) >= len(value) and len(chunks) == 1:
            remaining = value[target:].strip()
    return chunks
