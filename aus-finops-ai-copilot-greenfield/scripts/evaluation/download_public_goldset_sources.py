"""Download small, rights-cleared public inputs used by evaluation-only Gold Sets.

The files in ``artifacts/goldset/raw_sources`` are unsliced source evidence. They
are never loaded into production knowledge, Milvus, or business PostgreSQL.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUTPUT = ROOT / "artifacts/goldset/raw_sources/v1"
USER_AGENT = "aus-finops-goldset-fetch/1.0 (evaluation-only; contact project owner)"

SOURCES = (
    {
        "source_id": "oaic-app-guidelines-chapter-3",
        "url": "https://www.oaic.gov.au/__data/assets/pdf_file/0032/263777/12-May-Consolidated-APP-Guidelines-Updated-Chapter-3.pdf",
        "filename": "oaic-app-guidelines-chapter-3.pdf",
        "publisher": "Office of the Australian Information Commissioner",
        "content_type": "application/pdf",
        "public_use_basis": "OAIC publication; retain attribution and stated Creative Commons exceptions",
        "roles": ["document_ocr", "retrieval"],
    },
    {
        "source_id": "privacy-act-1988-latest",
        "url": "https://www.legislation.gov.au/C2004A03712/latest/text",
        "filename": "privacy-act-1988-latest.html",
        "publisher": "Federal Register of Legislation",
        "content_type": "text/html",
        "public_use_basis": "Australian Government public legislation register; attribution retained",
        "roles": ["retrieval"],
    },
    {
        "source_id": "corporations-act-2001-latest",
        "url": "https://www.legislation.gov.au/C2004A00818/latest/text",
        "filename": "corporations-act-2001-latest.html",
        "publisher": "Federal Register of Legislation",
        "content_type": "text/html",
        "public_use_basis": "Australian Government public legislation register; attribution retained",
        "roles": ["retrieval"],
    },
    {
        "source_id": "oaic-app-guidelines-web",
        "url": "https://www.oaic.gov.au/privacy/australian-privacy-principles/australian-privacy-principles-guidelines",
        "filename": "oaic-app-guidelines.html",
        "publisher": "Office of the Australian Information Commissioner",
        "content_type": "text/html",
        "public_use_basis": "OAIC public guidance page; retain attribution",
        "roles": ["retrieval"],
    },
)


def download(url: str) -> tuple[bytes, str]:
    request = Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
    with urlopen(request, timeout=60) as response:  # noqa: S310 - URLs are fixed above.
        content = response.read()
        content_type = response.headers.get_content_type()
    return content, content_type


def fetch_sources(output: Path) -> dict[str, object]:
    output.mkdir(parents=True, exist_ok=True)
    retrieved_at = datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    records: list[dict[str, object]] = []
    for source in SOURCES:
        content, actual_type = download(source["url"])
        target = output / source["filename"]
        target.write_bytes(content)
        records.append(
            {
                **source,
                "retrieved_at_utc": retrieved_at,
                "http_content_type": actual_type,
                "sha256": hashlib.sha256(content).hexdigest(),
                "byte_length": len(content),
                "path": target.name,
            }
        )
    manifest = {
        "manifest_schema_version": "1",
        "bundle_id": "public-evaluation-raw-sources",
        "version": "v1",
        "retrieved_at_utc": retrieved_at,
        "scope": "evaluation_only",
        "rights_review_status": "candidate_for_manual_review",
        "production_knowledge_approval": False,
        "sources": records,
    }
    canonical = json.dumps(manifest, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()
    manifest["manifest_sha256"] = hashlib.sha256(canonical).hexdigest()
    (output / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    (output / "README.md").write_text(
        "# 未切片公开评测源 v1\n\n"
        "本目录保存从官方公开页面下载的原始文件，供 Retrieval 和 Document/OCR Gold Set 做可追溯引用。"
        "文件保持未切片状态；它们是 evaluation-only 输入，不是生产知识库、Milvus 数据或业务事实。\n\n"
        "URL、抓取时间、内容类型、SHA-256、发布方和公开使用依据见 `manifest.json`。"
        "生产使用仍需独立的来源白名单、版本审批和知识发布流程。\n",
        encoding="utf-8",
    )
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    manifest = fetch_sources(args.output)
    print(json.dumps({"bundle_id": manifest["bundle_id"], "source_count": len(manifest["sources"])}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
