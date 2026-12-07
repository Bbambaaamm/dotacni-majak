"""Dotační maják ingestion pipeline primitives."""

from .artifacts import (
    ArtifactCacheEntry,
    ArtifactCacheRepository,
    ArtifactDownloadError,
    ArtifactDownloadPolicy,
    ArtifactDownloader,
    ArtifactInvariantError,
    ArtifactMimeRejected,
    ArtifactObservedState,
    DownloadedArtifact,
    InMemoryArtifactCacheRepository,
)
from .document_model import BlockKind, ParsedBlock, ParsedDocument, SourceAnchor
from .document_versions import (
    DocumentVersionChange,
    DocumentVersionObservation,
    SqliteDocumentVersionRepository,
)
from .field_evidence import (
    FieldEvidenceIntegrityError,
    FieldEvidenceRecord,
    FieldEvidenceRepository,
    VerificationStatus,
)
from .html_parser import HtmlDocumentError, HtmlParserPolicy, parse_html_document
from .pdf_parser import (
    PdfDependencyMissingError,
    PdfDocumentError,
    PdfEncryptedError,
    PdfParserPolicy,
    parse_pdf_document,
)
from .docx_parser import (
    DocxDependencyMissingError,
    DocxDocumentError,
    DocxParserPolicy,
    parse_docx_document,
)
from .structured_parser import (
    StructuredDependencyMissingError,
    StructuredDocumentError,
    StructuredParserPolicy,
    parse_json_document,
    parse_xml_document,
)
from .tabular_parser import (
    TabularDependencyMissingError,
    TabularDocumentError,
    TabularParserPolicy,
    parse_csv_document,
    parse_xlsx_document,
)
from .document_security import (
    DocumentKind,
    DocumentSecurityError,
    DocumentSecurityPolicy,
    InspectedDocument,
    OcrDecision,
    inspect_document,
    ocr_decision,
)
from .data_quality import (
    QualityGateConfig,
    QualityGateDecision,
    QualityGateStatus,
    QualityViolation,
    SourceRunObservation,
    SourceRunQualityGate,
)
from .orchestrator import (
    InMemoryIngestionRepository,
    IngestionItemRecord,
    IngestionLockLostError,
    IngestionOrchestrator,
    IngestionRepository,
    IngestionRunStatus,
    IngestionRunSummary,
    PassthroughRecordPipeline,
    RawSnapshotRequiredError,
    RecordPipeline,
)
from .collection import GrantCollectionResult, collect_searchable_grants
from .canonical_publisher import (
    CanonicalPublicationError,
    GrantPublicationResult,
    PublicationErrorCode,
    SqliteCanonicalPublisher,
)
from .normalization import (
    DotaceEuGrantNormalizer,
    EuFundingGrantNormalizer,
    GrantNormalizer,
    NsaGrantNormalizer,
    canonical_status,
    normalizer_for,
    record_content_hash,
    stable_programme_identity,
)
from .outbox import (
    InMemoryOutboxRepository,
    OutboxEvent,
    OutboxEventType,
    OutboxStatus,
)
from .outbox_worker import (
    OutboxHandler,
    OutboxWorker,
    OutboxWorkerResult,
    RetryPolicy,
)
from .sqlite_outbox import OutboxLeaseError, SqliteOutboxRepository
from .quarantine import (
    InMemoryQuarantineRepository,
    QuarantineItem,
    QuarantineReason,
)
from .quarantine_reprocess import QuarantineReprocessor, ReprocessResult
from .sqlite_quarantine import SqliteQuarantineRepository
from .presence import (
    PresenceRecord,
    PresenceReconciler,
    PresenceReconciliationResult,
    SqlitePresenceRepository,
)
from .health import (
    HealthReason,
    ScheduleHealthInput,
    SourceHealthEvaluator,
    SourceHealthSnapshot,
    SourceHealthStatus,
)
from .snapshot import LocalRawSnapshotStore, RawSnapshot, RawSnapshotStore
from .search_projection import SearchProjectionResult, SqliteSearchProjection
from .trusted_ingest import TrustedGrantIngestResult, TrustedGrantIngestor
from .source_records import (
    SourceRecordChange,
    SourceRecordObservation,
    SqliteSourceRecordRepository,
)
from .source_run_baselines import (
    BaselineConfig,
    InMemorySourceRunBaselineRepository,
    RollingBaselineCalculator,
    SourceRunBaseline,
    SourceRunBaselineRepository,
    SourceRunRecord,
    SqliteSourceRunBaselineRepository,
)
from .sqlite_repository import SqliteIngestionRepository
from .canonical_repository import (
    GrantCallRecord,
    GrantCallVersionRecord,
    ProgrammeRecord,
    ProviderRecord,
    RepositoryError,
    SqliteGrantCallRepository,
    SqliteGrantCallVersionRepository,
    SqliteProgrammeRepository,
    SqliteProviderRepository,
)
from .staging import (
    SqliteCanonicalStagingRepository,
    StagedCanonicalCandidate,
    StagingProvenanceStatus,
    StagingState,
    StagingValidationStatus,
)
from .status_reconciliation import (
    AuthorityLevel,
    SourceStatusMap,
    SOURCE_STATUS_MAPS,
    StatusConfidence,
    StatusFallbackPolicy,
    StatusReconciliationResult,
    StatusSignal,
    UNKNOWN_STATUS,
    canonical_status,
    reconcile_status,
)
from .state import IngestionState, PresenceState

__all__ = [
    "ArtifactCacheEntry", "ArtifactCacheRepository", "ArtifactDownloadError",
    "ArtifactDownloadPolicy", "ArtifactDownloader", "ArtifactInvariantError",
    "ArtifactMimeRejected", "ArtifactObservedState", "DownloadedArtifact",
    "InMemoryArtifactCacheRepository",
    "BlockKind", "ParsedBlock", "ParsedDocument", "SourceAnchor",
    "DocumentVersionChange", "DocumentVersionObservation",
    "SqliteDocumentVersionRepository",
    "FieldEvidenceIntegrityError", "FieldEvidenceRecord",
    "FieldEvidenceRepository", "VerificationStatus",
    "HtmlDocumentError", "HtmlParserPolicy", "parse_html_document",
    "PdfDependencyMissingError", "PdfDocumentError", "PdfEncryptedError",
    "PdfParserPolicy", "parse_pdf_document",
    "DocxDependencyMissingError", "DocxDocumentError",
    "DocxParserPolicy", "parse_docx_document",
    "StructuredDependencyMissingError", "StructuredDocumentError",
    "StructuredParserPolicy", "parse_json_document", "parse_xml_document",
    "TabularDependencyMissingError", "TabularDocumentError",
    "TabularParserPolicy", "parse_csv_document", "parse_xlsx_document",
    "DocumentKind", "DocumentSecurityError", "DocumentSecurityPolicy",
    "InspectedDocument", "OcrDecision", "inspect_document", "ocr_decision",
    "IngestionState", "PresenceState",
    "RawSnapshot", "RawSnapshotStore", "LocalRawSnapshotStore",
    "SearchProjectionResult", "SqliteSearchProjection",
    "TrustedGrantIngestResult", "TrustedGrantIngestor",
    "IngestionItemRecord", "IngestionLockLostError", "IngestionRepository",
    "InMemoryIngestionRepository", "SqliteIngestionRepository",
    "IngestionOrchestrator", "IngestionRunStatus", "IngestionRunSummary",
    "RecordPipeline", "PassthroughRecordPipeline", "RawSnapshotRequiredError",
    "QualityGateConfig", "QualityGateDecision", "QualityGateStatus",
    "QualityViolation", "SourceRunObservation", "SourceRunQualityGate",
    "HealthReason", "ScheduleHealthInput", "SourceHealthEvaluator",
    "SourceHealthSnapshot", "SourceHealthStatus",
    "GrantCollectionResult", "collect_searchable_grants",
    "CanonicalPublicationError", "GrantPublicationResult",
    "PublicationErrorCode", "SqliteCanonicalPublisher",
    "GrantNormalizer", "NsaGrantNormalizer", "DotaceEuGrantNormalizer",
    "EuFundingGrantNormalizer", "canonical_status", "normalizer_for",
    "record_content_hash", "stable_programme_identity",
    "OutboxEvent", "OutboxEventType", "OutboxStatus",
    "InMemoryOutboxRepository", "SqliteOutboxRepository", "OutboxLeaseError",
    "OutboxHandler", "OutboxWorker", "OutboxWorkerResult", "RetryPolicy",
    "QuarantineItem", "QuarantineReason", "InMemoryQuarantineRepository",
    "SqliteQuarantineRepository", "QuarantineReprocessor", "ReprocessResult",
    "PresenceRecord", "PresenceReconciler", "PresenceReconciliationResult",
    "SqlitePresenceRepository",
    "SourceRecordChange", "SourceRecordObservation",
    "SqliteSourceRecordRepository",
    "BaselineConfig", "InMemorySourceRunBaselineRepository",
    "RollingBaselineCalculator", "SourceRunBaseline",
    "SourceRunBaselineRepository", "SourceRunRecord",
    "SqliteSourceRunBaselineRepository",
    "SqliteCanonicalStagingRepository", "StagedCanonicalCandidate",
    "StagingProvenanceStatus", "StagingState", "StagingValidationStatus",
    "ProviderRecord", "SqliteProviderRepository",
    "ProgrammeRecord", "SqliteProgrammeRepository",
    "GrantCallRecord", "SqliteGrantCallRepository",
    "GrantCallVersionRecord", "SqliteGrantCallVersionRepository",
    "StatusConfidence", "StatusFallbackPolicy", "StatusReconciliationResult",
    "StatusSignal", "UNKNOWN_STATUS", "SourceStatusMap", "SOURCE_STATUS_MAPS",
    "AuthorityLevel", "reconcile_status",
    "RepositoryError",
]
