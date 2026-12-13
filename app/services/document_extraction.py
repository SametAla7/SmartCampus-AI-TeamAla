"""Extract section-aware text from institutional PDF and DOCX files."""

from dataclasses import dataclass
from pathlib import Path


class DocumentExtractionError(ValueError):
    """Raised when a file has no usable text or cannot be parsed."""


@dataclass(frozen=True)
class ExtractedSection:
    titre: str
    texte: str


@dataclass(frozen=True)
class ExtractionResult:
    sections: tuple[ExtractedSection, ...]
    complete: bool
    warnings: tuple[str, ...]


def extract_document(path: Path, media_type: str, original_name: str) -> ExtractionResult:
    extension = Path(original_name).suffix.lower()
    if extension == ".pdf" or media_type == "application/pdf":
        return _extract_pdf(path)
    if extension == ".docx" or media_type == "application/vnd.openxmlformats-officedocument.wordprocessingml.document":
        return _extract_docx(path)
    raise DocumentExtractionError("Format non pris en charge pour l'extraction (PDF ou DOCX requis).")


def _extract_pdf(path: Path) -> ExtractionResult:
    from pypdf import PdfReader

    try:
        reader = PdfReader(path, strict=False)
        sections: list[ExtractedSection] = []
        warnings: list[str] = []
        for page_number, page in enumerate(reader.pages, start=1):
            try:
                text = (page.extract_text() or "").strip()
            except Exception as exc:  # a damaged page should not discard readable pages
                warnings.append(f"Page {page_number}: extraction impossible ({type(exc).__name__}).")
                continue
            if not text:
                warnings.append(f"Page {page_number}: aucun texte extractible (page scannee ou protegee).")
                continue
            sections.append(ExtractedSection(titre=f"Page {page_number}", texte=text))
        if not sections:
            raise DocumentExtractionError("Aucun texte lisible; le PDF est peut-etre scanne. L'OCR n'est pas active.")
        return ExtractionResult(tuple(sections), not warnings, tuple(warnings))
    except DocumentExtractionError:
        raise
    except Exception as exc:
        raise DocumentExtractionError(f"Le PDF est illisible ({type(exc).__name__}).") from exc


def _extract_docx(path: Path) -> ExtractionResult:
    from docx import Document as WordDocument
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    try:
        document = WordDocument(path)
        sections: list[ExtractedSection] = []
        active_title = "Document"
        active_parts: list[str] = []

        def flush() -> None:
            text = "\n".join(part for part in active_parts if part).strip()
            if text:
                sections.append(ExtractedSection(active_title, text))
            active_parts.clear()

        for block in document.iter_inner_content():
            if isinstance(block, Paragraph):
                paragraph_text = block.text.strip()
                if not paragraph_text:
                    continue
                style_name = (block.style.name or "").strip()
                if style_name.lower().startswith("heading") or style_name.lower() in {"title", "subtitle"}:
                    flush()
                    active_title = paragraph_text
                else:
                    active_parts.append(paragraph_text)
            elif isinstance(block, Table):
                rows = []
                for row in block.rows:
                    cells = [" ".join(p.text.strip() for p in cell.paragraphs if p.text.strip()) for cell in row.cells]
                    rows.append(" | ".join(cell for cell in cells if cell))
                table_text = "\n".join(row for row in rows if row)
                if table_text:
                    active_parts.append(table_text)
        flush()
        if not sections:
            raise DocumentExtractionError("Le DOCX ne contient aucun paragraphe ou tableau avec du texte.")
        return ExtractionResult(tuple(sections), True, ())
    except DocumentExtractionError:
        raise
    except Exception as exc:
        raise DocumentExtractionError(f"Le DOCX est illisible ({type(exc).__name__}).") from exc
