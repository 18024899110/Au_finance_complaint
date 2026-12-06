"""Typed contracts for Case attachment processing."""

from datetime import datetime
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, PositiveInt


class AttachmentProcessingStatus(StrEnum):
    LEGACY_REFERENCE = "legacy_reference"
    UPLOADED = "uploaded"
    SCANNING = "scanning"
    PARSING = "parsing"
    OCR = "ocr"
    INDEXING = "indexing"
    READY = "ready"
    READY_WITH_WARNING = "ready_with_warning"
    QUARANTINED = "quarantined"
    FAILED = "failed"


class AttachmentLifecycleStatus(StrEnum):
    ACTIVE = "active"
    SUPERSEDED = "superseded"
    WITHDRAWN = "withdrawn"
    REJECTED_LIMIT = "rejected_limit"


class ProcessingStage(StrEnum):
    ADMISSION = "admission"
    MALWARE_SCAN = "malware_scan"
    SANITIZE = "sanitize"
    OCR = "ocr"
    PARSE = "parse"
    CHUNK = "chunk"
    INDEX = "index"
    RECONCILE = "reconcile"


class ExtractionQuality(StrEnum):
    NORMAL = "normal"
    LOW_CONFIDENCE_OCR = "low_confidence_ocr"


class AttachmentFailureCode(StrEnum):
    FILE_COUNT_LIMIT = "file_count_limit"
    FILE_SIZE_LIMIT = "file_size_limit"
    CASE_SIZE_LIMIT = "case_size_limit"
    CASE_PAGE_LIMIT = "case_page_limit"
    UNSUPPORTED_TYPE = "unsupported_type"
    TYPE_SIGNATURE_MISMATCH = "type_signature_mismatch"
    PASSWORD_PROTECTED = "password_protected"
    MALWARE_DETECTED = "malware_detected"
    DETERMINISTIC_THREAT = "deterministic_threat"
    SUSPICIOUS_INSTRUCTION_CONTENT = "suspicious_instruction_content"
    SANITIZER_UNAVAILABLE = "sanitizer_unavailable"
    OCR_UNAVAILABLE = "ocr_unavailable"
    PARSE_FAILED = "parse_failed"
    INDEX_FAILED = "index_failed"
    CANCELLED = "cancelled"


class AttachmentSafetyFindingType(StrEnum):
    MALWARE = "malware"
    DETERMINISTIC_THREAT = "deterministic_threat"
    MACRO = "macro"
    EMBEDDED_OBJECT = "embedded_object"
    EXTERNAL_LINK = "external_link"
    HIDDEN_CONTENT = "hidden_content"
    SUSPICIOUS_INSTRUCTION_CONTENT = "suspicious_instruction_content"


class QuarantineReviewability(StrEnum):
    HARD_REJECT = "hard_reject"
    HUMAN_REVIEWABLE = "human_reviewable"


class QuarantineDisposition(StrEnum):
    PENDING_REVIEW = "pending_review"
    RELEASE_APPROVED = "release_approved"
    RELEASE_DENIED = "release_denied"


class AttachmentLimits(BaseModel):
    """Immutable effective limits. Tenant settings may only lower these values."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    max_files_per_case: PositiveInt = 10
    max_file_bytes: PositiveInt = 20_000_000
    max_case_bytes: PositiveInt = 100_000_000
    max_case_pages: PositiveInt = 300


class AttachmentReadinessRef(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    attachment_id: UUID
    source_version_id: UUID
    status: AttachmentProcessingStatus
    version: PositiveInt
    page_count: int | None
    extraction_quality: ExtractionQuality | None
    warning_codes: tuple[str, ...] = Field(default_factory=tuple)


class ClaimedProcessingJob(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    processing_job_id: UUID
    tenant_id: UUID
    case_id: UUID
    attachment_id: UUID
    source_version_id: UUID
    current_stage: ProcessingStage
    lease_owner: str
    lease_token: UUID
    lease_expires_at: datetime
    version: PositiveInt
