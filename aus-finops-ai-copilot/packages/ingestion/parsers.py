"""
Document parsers — extract structured text from PDF, DOCX, and TXT files.

Each parser returns a ParsedDocument with:
  - full extracted text
  - list of PageSection objects (section title, page number, raw text)

Design constraints:
  - Must handle poorly-formatted PDFs common in financial services (scanned forms,
    redlined contracts, product disclosure statements)
  - Preserve structural signals: section headings, numbered clauses, tables
  - Strip headers/footers, page numbers, watermarks where detectable
  - Return empty sections rather than raising on malformed input
"""
from __future__ import annotations

import io
import re
from dataclasses import dataclass, field

import structlog

logger = structlog.get_logger(__name__)


@dataclass
class PageSection:
    """A logical text section extracted from a document."""
    text: str
    page_number: int | None = None
    section_title: str | None = None
    section_number: str | None = None


@dataclass
class ParsedDocument:
    """Output of any document parser."""
    full_text: str
    sections: list[PageSection] = field(default_factory=list)
    page_count: int = 0
    metadata: dict = field(default_factory=dict)

    @property
    def has_content(self) -> bool:
        return bool(self.full_text.strip())


# ── Section heading detection ─────────────────────────────────────────────────

# Matches: "3.2 Hardship Policy", "SECTION 4 — Complaints", "Part A: Overview"
_HEADING_RE = re.compile(
    r"^(?:"
    r"(?:Part|Section|Chapter|Clause|Article)\s+[A-Z0-9][\w.]*\s*[:\-—]?\s*"
    r"|(?:[A-Z][A-Z\s]{2,})\s*$"                # ALL CAPS headers
    r"|(?:\d+(?:\.\d+)*)\s+[A-Z]"               # Numbered: "2.3 Eligibility"
    r")",
    re.MULTILINE,
)

def _detect_section(line: str) -> bool:
    return bool(_HEADING_RE.match(line.strip()))


# ── PDF Parser ────────────────────────────────────────────────────────────────

def parse_pdf(data: bytes) -> ParsedDocument:
    """
    Parse a PDF file into structured text using pypdf.

    Attempts to extract text page-by-page. Each page becomes a PageSection.
    Section headings within pages are detected with regex heuristics.
    """
    try:
        from pypdf import PdfReader
    except ImportError:
        raise ImportError("pypdf is required for PDF parsing: pip install pypdf")

    reader = PdfReader(io.BytesIO(data))
    sections: list[PageSection] = []
    all_text_parts: list[str] = []

    for page_idx, page in enumerate(reader.pages, start=1):
        raw = page.extract_text() or ""
        # Normalize whitespace while preserving line breaks
        text = re.sub(r" {3,}", "  ", raw).strip()
        # 处理空格
        if not text:
            continue

        all_text_parts.append(text)
        # 把每一页的text添加到all_text_parts中

        # Split page into sub-sections by heading detection
        lines = text.splitlines()
        current_title: str | None = None
        current_lines: list[str] = []

        for line in lines:
            if _detect_section(line):
                if current_lines:
                    sections.append(PageSection(
                        text="\n".join(current_lines).strip(),
                        page_number=page_idx,
                        section_title=current_title,
                    ))
                current_title = line.strip()
                current_lines = []
            else:
                current_lines.append(line)
        # 如果是标题 用正则检测出像section开头的line 要加一个分段号 再将目前所有累积的current_lines丢到sections中 再重置current_lines
        # 如果不是标题 则继续添加到current_lines中

        if current_lines:
            sections.append(PageSection(
                text="\n".join(current_lines).strip(),
                page_number=page_idx,
                section_title=current_title,
            ))
        #如果剩下的current_lines不为空 则将剩下的current_lines丢到sections中

    full_text = "\n\n".join(all_text_parts)
    logger.debug(
        "pdf_parsed",
        pages=len(reader.pages),
        sections=len(sections),
        chars=len(full_text),
    )
    return ParsedDocument(
        full_text=full_text,
        sections=sections,
        page_count=len(reader.pages),
        metadata={"source_format": "pdf"},
    )


# ── DOCX Parser ───────────────────────────────────────────────────────────────

_HEADING_STYLES = {
    "Heading 1", "Heading 2", "Heading 3", "Heading 4",
    "Title", "Subtitle",
}

def parse_docx(data: bytes) -> ParsedDocument:
    """
    Parse a DOCX file into structured text using python-docx.

    Uses Word paragraph styles to identify section headings natively —
    more reliable than regex on DOCX content.
    """
    try:
        from docx import Document as DocxDocument
    except ImportError:
        raise ImportError("python-docx is required: pip install python-docx")

    doc = DocxDocument(io.BytesIO(data))
    sections: list[PageSection] = []
    current_title: str | None = None
    current_paragraphs: list[str] = []
    all_text_parts: list[str] = []

    for para in doc.paragraphs:
        text = para.text.strip()
        if not text:
            continue

        all_text_parts.append(text)

        style_name = para.style.name if para.style else ""
        is_heading = style_name in _HEADING_STYLES or (
            para.runs and any(r.bold for r in para.runs) and len(text) < 120
        )

        if is_heading:
            if current_paragraphs:
                sections.append(PageSection(
                    text="\n".join(current_paragraphs),
                    section_title=current_title,
                ))
            current_title = text
            current_paragraphs = []
        else:
            current_paragraphs.append(text)

    if current_paragraphs:
        sections.append(PageSection(
            text="\n".join(current_paragraphs),
            section_title=current_title,
        ))

    full_text = "\n\n".join(all_text_parts)
    logger.debug(
        "docx_parsed",
        sections=len(sections),
        chars=len(full_text),
    )
    return ParsedDocument(
        full_text=full_text,
        sections=sections,
        metadata={"source_format": "docx"},
    )


# ── Plain text parser ─────────────────────────────────────────────────────────

def parse_txt(data: bytes, encoding: str = "utf-8") -> ParsedDocument:
    """
    Parse a plain text file. Falls back to latin-1 on UTF-8 decode error.

    Applies the same heading regex as the PDF parser to detect structure.
    """
    try:
        text = data.decode(encoding)
    except UnicodeDecodeError:
        text = data.decode("latin-1", errors="replace")

    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = text.splitlines()
    sections: list[PageSection] = []
    current_title: str | None = None
    current_lines: list[str] = []

    for line in lines:
        if _detect_section(line):
            if current_lines:
                sections.append(PageSection(
                    text="\n".join(current_lines).strip(),
                    section_title=current_title,
                ))
            current_title = line.strip()
            current_lines = []
        else:
            current_lines.append(line)
            
    # 一页的line遍历完 将current_lines添加到sections中
    if current_lines:
        sections.append(PageSection(
            text="\n".join(current_lines).strip(),
            section_title=current_title,
        ))

    logger.debug("txt_parsed", sections=len(sections), chars=len(text))
    return ParsedDocument(
        full_text=text,
        sections=sections,
        metadata={"source_format": "txt"},
    )


# ── Dispatcher ────────────────────────────────────────────────────────────────

def parse_document(data: bytes, content_type: str, filename: str = "") -> ParsedDocument:
    """
    Dispatch to the correct parser based on content_type or filename extension.
    Raises ValueError for unsupported formats.
    """
    ct = content_type.lower()
    fn = filename.lower()

    if ct == "application/pdf" or fn.endswith(".pdf"):
        return parse_pdf(data)
    elif ct in (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "application/msword",
    ) or fn.endswith((".docx", ".doc")):
        return parse_docx(data)
    elif ct in ("text/plain", "text/markdown") or fn.endswith((".txt", ".md")):
        return parse_txt(data)
    else:
        raise ValueError(
            f"Unsupported document format: content_type={content_type!r} filename={filename!r}. "
            "Supported: PDF, DOCX, TXT."
        )
