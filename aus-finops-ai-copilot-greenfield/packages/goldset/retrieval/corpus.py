"""Content-addressed synthetic retrieval corpus for evaluation-only runs."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from packages.schemas.retrieval_types import RetrievalDomain


class CorpusValidationError(ValueError):
    """The evaluation corpus is malformed or its hashes do not match."""


class RetrievalCorpusRecord(BaseModel):
    """The PostgreSQL authority projection used by an isolated evaluation adapter."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    entity_id: str = Field(min_length=1)
    child_chunk_id: UUID
    parent_chunk_id: UUID
    source_id: UUID
    source_version_id: UUID
    domain: RetrievalDomain
    tenant_id: UUID | None = None
    case_id: UUID | None = None
    content_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    canonical_text: str = Field(min_length=1)
    search_text: str = Field(min_length=1)
    lifecycle_status: Literal["active", "withdrawn", "superseded"]
    approval_status: Literal["approved", "pending_review", "rejected"]
    activation_status: Literal["active", "suspended", "withdrawn", "superseded"]
    index_visibility: Literal["staged", "searchable", "retired"]
    effective_from: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    effective_to: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    coverage_labels: frozenset[str] = Field(default_factory=frozenset)


@dataclass(frozen=True, slots=True)
class RetrievalCorpus:
    corpus_id: str
    version: str
    records_hash: str
    manifest_hash: str
    records: tuple[RetrievalCorpusRecord, ...]

    def by_chunk_id(self) -> dict[UUID, RetrievalCorpusRecord]:
        return {record.child_chunk_id: record for record in self.records}


def load_corpus(manifest_path: Path) -> RetrievalCorpus:
    manifest = _load_json(manifest_path)
    records_path = manifest_path.parent / _required_string(manifest, "records_file")
    records_bytes = records_path.read_bytes()
    records_hash = _sha256(records_bytes)
    if records_hash != _required_hash(manifest, "records_sha256"):
        raise CorpusValidationError("corpus records hash does not match manifest")
    records: list[RetrievalCorpusRecord] = []
    try:
        for line in records_bytes.decode("utf-8").splitlines():
            if line.strip():
                records.append(RetrievalCorpusRecord.model_validate_json(line))
    except (UnicodeDecodeError, ValueError) as error:
        raise CorpusValidationError("corpus records must contain valid UTF-8 JSONL") from error
    if not records:
        raise CorpusValidationError("corpus must contain at least one record")
    _validate_records(records)
    expected_manifest_hash = _manifest_hash(manifest, records_hash)
    if expected_manifest_hash != _required_hash(manifest, "corpus_manifest_sha256"):
        raise CorpusValidationError("corpus manifest hash does not match canonical content")
    return RetrievalCorpus(
        corpus_id=_required_string(manifest, "corpus_id"),
        version=_required_string(manifest, "version"),
        records_hash=records_hash,
        manifest_hash=expected_manifest_hash,
        records=tuple(records),
    )


def _validate_records(records: list[RetrievalCorpusRecord]) -> None:
    chunk_ids = [record.child_chunk_id for record in records]
    if len(chunk_ids) != len(set(chunk_ids)):
        raise CorpusValidationError("child chunk IDs must be unique")
    for record in records:
        if record.domain is RetrievalDomain.OFFICIAL_POLICY:
            if record.tenant_id is not None or record.case_id is not None:
                raise CorpusValidationError("official policy records cannot carry tenant or Case scope")
        elif record.tenant_id is None:
            raise CorpusValidationError("tenant-scoped records require tenant_id")
        if record.case_id is not None and record.domain is not RetrievalDomain.CASE_ATTACHMENT:
            raise CorpusValidationError("case_id is only valid for case_attachment records")
        if record.lifecycle_status != "active" and record.index_visibility == "searchable":
            raise CorpusValidationError("non-active records cannot be searchable")
        if record.activation_status != "active" and record.index_visibility == "searchable":
            raise CorpusValidationError("non-active activation cannot be searchable")
        if record.approval_status != "approved" and record.index_visibility == "searchable":
            raise CorpusValidationError("unapproved records cannot be searchable")


def _load_json(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise CorpusValidationError(f"cannot read corpus manifest: {path}") from error
    if not isinstance(payload, dict):
        raise CorpusValidationError("corpus manifest must be a JSON object")
    return payload


def _required_string(payload: dict[str, Any], name: str) -> str:
    value = payload.get(name)
    if not isinstance(value, str) or not value.strip():
        raise CorpusValidationError(f"manifest field {name} must be a non-empty string")
    return value


def _required_hash(payload: dict[str, Any], name: str) -> str:
    value = _required_string(payload, name)
    if not re.fullmatch(r"[a-f0-9]{64}", value):
        raise CorpusValidationError(f"manifest field {name} must be a SHA-256 hash")
    return value


def _manifest_hash(manifest: dict[str, Any], records_hash: str) -> str:
    canonical = {
        "corpus_id": _required_string(manifest, "corpus_id"),
        "version": _required_string(manifest, "version"),
        "governance_basis": _required_string(manifest, "governance_basis"),
        "records_file": _required_string(manifest, "records_file"),
        "records_sha256": records_hash,
    }
    return _sha256(json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode())


def _sha256(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser(description="Validate an evaluation-only retrieval corpus")
    parser.add_argument("manifest", type=Path)
    args = parser.parse_args()
    corpus = load_corpus(args.manifest)
    print(f"validated {corpus.corpus_id}@{corpus.version}: {len(corpus.records)} records")


if __name__ == "__main__":
    main()
