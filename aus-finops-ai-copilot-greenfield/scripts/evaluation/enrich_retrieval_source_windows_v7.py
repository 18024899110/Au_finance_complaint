"""Attach reviewed surrounding public-source context to Retrieval v7 windows."""

from __future__ import annotations

import hashlib
import json
import re
from html.parser import HTMLParser
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[2]
INPUT = ROOT / "artifacts/goldset/retrieval/v7/source-windows.jsonl"
OUT = ROOT / "artifacts/goldset/retrieval/v7/context"


class _TextParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        self.parts.append(data)

    def text(self) -> str:
        return re.sub(r"\s+", " ", " ".join(self.parts)).strip()


def _fetch_text(url: str) -> str:
    request = Request(url, headers={"User-Agent": "au-finops-evaluation/1.0"})
    with urlopen(request, timeout=45) as response:  # noqa: S310 - fixed public evaluation URLs
        payload = response.read()
    parser = _TextParser()
    parser.feed(payload.decode("utf-8", errors="replace"))
    return parser.text()


def _words(text: str) -> list[str]:
    return text.split()


def _window(text: str, anchors: tuple[str, ...], radius: int = 2400) -> str:
    tokens = _words(text)
    lowered = [token.casefold().strip(".,:;()[]") for token in tokens]
    for anchor in anchors:
        needle = anchor.casefold().split()
        for index in range(0, max(0, len(lowered) - len(needle) + 1)):
            if lowered[index : index + len(needle)] == needle:
                start = max(0, index - radius)
                end = min(len(tokens), index + len(needle) + radius)
                return " ".join(tokens[start:end])
    raise ValueError(f"anchor not found: {anchors}")


def _sha256(text: str | bytes) -> str:
    payload = text if isinstance(text, bytes) else text.encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def build() -> Path:
    rows = [json.loads(line) for line in INPUT.read_text(encoding="utf-8").splitlines() if line.strip()]
    sources: dict[str, str] = {
        "corporations-act-2001-latest": "https://www.legislation.gov.au/C2004A00818/2026-07-01/2026-07-01/text/original/epub/OEBPS/document_4/document_4.html",
        "privacy-act-1988-latest": "https://www.legislation.gov.au/C2004A03712/2026-07-01/2026-07-01/text/original/epub/OEBPS/document_1/document_1.html",
        "oaic-app-guidelines-web": "https://www.oaic.gov.au/privacy/australian-privacy-principles/australian-privacy-principles-guidelines",
    }
    texts = {source_id: _fetch_text(url) for source_id, url in sources.items()}
    texts["oaic-app-guidelines-chapter-3"] = (
        ROOT / "artifacts/goldset/document_ocr/oaic-text.txt"
    ).read_text(encoding="utf-8")
    anchors = {
        "corp-s912a": ("efficiently honestly and fairly",),
        "corp-s912a-records": ("adequate resources",),
        "privacy-app6": ("primary purpose of collection",),
        "privacy-app11": ("misuse interference and loss",),
        "oaic-guideline-status": ("not legally binding",),
        "oaic-web-guideline-scope": ("mandatory requirements",),
    }
    for row in rows:
        example_id = str(row["example_id"])
        if example_id in anchors:
            context = _window(texts[str(row["raw_source_id"])], anchors[example_id])
            row["context_text"] = context
            row["context_text_sha256"] = _sha256(context)
        else:
            row["context_text"] = row["canonical_text"]
            row["context_text_sha256"] = row["canonical_text_sha256"]
    OUT.mkdir(parents=True, exist_ok=True)
    data = "".join(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n" for row in rows).encode("utf-8")
    (OUT / "source-windows-context.jsonl").write_bytes(data)
    base = {
        "bundle_id": "retrieval-source-windows-context-v7",
        "version": "v7-context",
        "source_windows_file": "source-windows-context.jsonl",
        "source_windows_sha256": _sha256(data),
        "parent_manifest": "../manifest.json",
        "evaluation_only": True,
    }
    base["manifest_sha256"] = _sha256(json.dumps(base, sort_keys=True, separators=(",", ":")).encode("utf-8"))
    (OUT / "manifest.json").write_text(json.dumps(base, indent=2) + "\n", encoding="utf-8")
    return OUT


if __name__ == "__main__":
    print(build())
