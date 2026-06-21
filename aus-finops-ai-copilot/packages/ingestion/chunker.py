"""
Semantic chunker — split parsed documents into embedding-ready chunks.

Strategy (ordered by preference):
  1. Section-aware: split at structural section boundaries first
  2. Token-aware: further split sections exceeding max_tokens at sentence boundaries
  3. Overlap: add trailing overlap from the previous chunk to preserve context

Design goals:
  - Each chunk contains enough context to be self-contained for retrieval
  - Metadata (section_title, page_number, section_number) is preserved per-chunk
    for accurate citation attribution
  - Token count is computed with tiktoken for embedding model compatibility
  - Chunks are deterministic: same input → same output (idempotent re-runs)

Defaults (overridable via Settings):
  - max_tokens:  800  (well below text-embedding-3-small 8192 limit)
  - overlap_tokens: 100
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import structlog

if TYPE_CHECKING:
    from packages.ingestion.parsers import PageSection, ParsedDocument

logger = structlog.get_logger(__name__)

# Sentence boundary regex (handles "Mr. Smith" false positives reasonably)
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z\d])")


def _get_encoder(model: str = "cl100k_base"):
    """Lazy tiktoken import — only loaded when chunker is used."""
    try:
        import tiktoken
        return tiktoken.get_encoding(model)
    except ImportError:
        raise ImportError("tiktoken is required for token-aware chunking: pip install tiktoken")


def _count_tokens(text: str, encoder) -> int:
    return len(encoder.encode(text))


def _split_by_sentences(text: str) -> list[str]:
    """Split text into sentence-boundary segments."""
    parts = _SENTENCE_END.split(text)
    return [p.strip() for p in parts if p.strip()]


@dataclass
class DocumentChunk:
    """A single chunk ready for embedding and indexing."""
    content: str
    token_count: int
    document_title: str
    document_type: str
    product_area: str
    section_title: str | None
    section_number: str | None
    page_number: int | None
    sensitivity: str = "internal"
    permission_scope: str = "all_roles"
    chunk_index: int = 0          # 0-based position within document
    metadata: dict = field(default_factory=dict)


def chunk_document(
    parsed: "ParsedDocument",
    document_title: str,
    document_type: str,
    product_area: str,
    sensitivity: str = "internal",
    permission_scope: str = "all_roles",
    max_tokens: int = 800,
    overlap_tokens: int = 100,
) -> list[DocumentChunk]:
    """
    Convert a ParsedDocument into a list of DocumentChunks.

    Uses section boundaries as primary split points, then sentence boundaries
    for sections exceeding max_tokens, with token-count overlap for context.

    Args:
        parsed:           Output from parse_document()
        document_title:   Human-readable title stored per-chunk for citations
        document_type:    policy | product_terms | historical_case | template | manual
        product_area:     Scopes retrieval to relevant product domain
        sensitivity:      internal | confidential | restricted
        permission_scope: Controls which roles can retrieve this chunk
        max_tokens:       Maximum tokens per chunk (hard cap)
        overlap_tokens:   Tokens from end of previous chunk prepended to next

    Returns:
        Ordered list of DocumentChunk objects
    """
    try:
        encoder = _get_encoder()
    except ImportError as e:
        logger.warning("tiktoken_unavailable_using_word_count", error=str(e))
        encoder = None  # type: ignore

    def count(text: str) -> int:
        if encoder:
            return _count_tokens(text, encoder)
        return len(text.split())  # rough fallback

    chunks: list[DocumentChunk] = []
    chunk_idx = 0
    prev_overlap_text: str = ""

    # If no sections were detected (flat document), treat the whole text as one section
    if not parsed.sections:
        sections = [type("S", (), {
            "text": parsed.full_text,
            "section_title": None,
            "section_number": None,
            "page_number": None,
        })()]
    else:
        sections = parsed.sections  # type: ignore[assignment]

    for section in sections:
        text = section.text.strip()
        if not text:
            continue

        # Prepend overlap from previous chunk
        if prev_overlap_text:
            text = prev_overlap_text + "\n" + text

        section_tokens = count(text)

        if section_tokens <= max_tokens:
            # Section fits in one chunk 直接整段放
            chunks.append(DocumentChunk(
                content=text,
                token_count=section_tokens,
                document_title=document_title,
                document_type=document_type,
                product_area=product_area,
                section_title=getattr(section, "section_title", None),
                section_number=getattr(section, "section_number", None),
                page_number=getattr(section, "page_number", None),
                sensitivity=sensitivity,
                permission_scope=permission_scope,
                chunk_index=chunk_idx,
            ))
            chunk_idx += 1
            # Compute overlap for next chunk
            prev_overlap_text = _tail_tokens(text, overlap_tokens, count)
        else:
            # Section exceeds max — split at sentence boundaries
            sentences = _split_by_sentences(text)
            current_sentences: list[str] = []
            current_tokens = 0

            for sentence in sentences:
                sent_tokens = count(sentence)

                if current_tokens + sent_tokens > max_tokens and current_sentences:
                    # Flush current buffer
                    chunk_text = " ".join(current_sentences)
                    chunks.append(DocumentChunk(
                        content=chunk_text,
                        token_count=count(chunk_text),
                        document_title=document_title,
                        document_type=document_type,
                        product_area=product_area,
                        section_title=getattr(section, "section_title", None),
                        section_number=getattr(section, "section_number", None),
                        page_number=getattr(section, "page_number", None),
                        sensitivity=sensitivity,
                        permission_scope=permission_scope,
                        chunk_index=chunk_idx,
                    ))
                    chunk_idx += 1
                    # Start next chunk with overlap from end of current
                    overlap_sentences = _tail_sentences(current_sentences, overlap_tokens, count)
                    current_sentences = overlap_sentences + [sentence]
                    current_tokens = count(" ".join(current_sentences))
                else:
                    current_sentences.append(sentence)
                    current_tokens += sent_tokens

            # Flush remaining sentences
            if current_sentences:
                chunk_text = " ".join(current_sentences)
                chunks.append(DocumentChunk(
                    content=chunk_text,
                    token_count=count(chunk_text),
                    document_title=document_title,
                    document_type=document_type,
                    product_area=product_area,
                    section_title=getattr(section, "section_title", None),
                    section_number=getattr(section, "section_number", None),
                    page_number=getattr(section, "page_number", None),
                    sensitivity=sensitivity,
                    permission_scope=permission_scope,
                    chunk_index=chunk_idx,
                ))
                chunk_idx += 1
                prev_overlap_text = _tail_tokens(chunk_text, overlap_tokens, count)

    logger.info(
        "document_chunked",
        document_title=document_title,
        sections=len(parsed.sections),
        chunks=len(chunks),
        total_tokens=sum(c.token_count for c in chunks),
    )
    return chunks


# ── Helpers ───────────────────────────────────────────────────────────────────

def _tail_tokens(text: str, target_tokens: int, count_fn) -> str:
    """Return the last ~target_tokens tokens of text."""
    words = text.split()
    # Rough: words ≈ tokens for English; trim until close enough
    tail = words[:]
    while tail and count_fn(" ".join(tail)) > target_tokens:
        #因为tail只是单词的列表 要通过count_fn计算token数 然后比较 如果大于target_tokens 则去掉第一个单词
        # 然后继续比较 直到小于target_tokens 为止 这种写法是严格限制不超出 下面的tail_sentences是允许略微超出 但至少凑够
        #因为假如超出则会一直卡在while循环中无法跳出
        tail = tail[1:]
    # 最后返回单词列表拼接成的字符串
    return " ".join(tail)


def _tail_sentences(sentences: list[str], target_tokens: int, count_fn) -> list[str]:
    """Return the minimum trailing sentences whose total token count ≈ target."""
    tail: list[str] = []
    for s in reversed(sentences):
        tail.insert(0, s)
        if count_fn(" ".join(tail)) >= target_tokens:
            break
        #先插再比 允许略微超出 或者说至少凑够 这就是和上面tail_tokens的区别
        #假如没凑满target_tokens,则也是卡在循环里无法跳出
    return tail
