"""Strict Pydantic v2 HTTP request & response contracts for DATA-004 Workspace CSV Export."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ExportDisclosureOptionsBody(_StrictModel):
    includePrivateNotes: bool = False
    includeCommunicationContent: bool = False
    includeUnsentDrafts: bool = False
    includeProviderReferences: bool = False


class ExportCategoryContract(_StrictModel):
    key: str
    label: str
    description: str
    milestone: str
    available: bool


class ExportDatasetContract(_StrictModel):
    key: str
    category: str
    label: str
    description: str
    milestone: str
    selectable: bool
    dependencies: list[str]
    requiredDisclosure: str | None = None
    hasPrivateFields: bool
    isFinancial: bool
    available: bool
    unavailableReason: str | None = None


class ExportLimitsContract(_StrictModel):
    maxActiveGenerations: int
    maxAvailableArchives: int
    maxConcurrentDownloads: int
    maxRollingHourGenerations: int
    maxRollingDayGenerations: int
    artifactLifetimeMinutes: int
    maxCsvRows: int
    maxUncompressedMiB: int
    maxZipMiB: int


class ExportCatalogResponse(_StrictModel):
    formatVersion: str
    coverageScope: Literal["core_records", "full_records"]
    accessMode: Literal["hosted", "standalone"]
    outstandingMilestoneBCategories: list[str]
    readBlockedModules: list[str]
    sourceReadOnlyWarning: bool
    reusableSelection: list[str] | None = None
    categories: list[ExportCategoryContract]
    datasets: list[ExportDatasetContract]
    limits: ExportLimitsContract


class ExportPreviewRequest(_StrictModel):
    formatVersion: str | None = Field(default=None, max_length=16)
    datasets: list[str] = Field(min_length=1, max_length=64)
    disclosures: ExportDisclosureOptionsBody = Field(default_factory=ExportDisclosureOptionsBody)


class ExportPreviewItem(_StrictModel):
    datasetKey: str
    category: str
    label: str
    selectionOrigin: Literal["selected", "required"]
    estimatedRows: int | None = None
    dependencies: list[str]


class ExportBlockedItem(_StrictModel):
    datasetKey: str
    category: str
    label: str
    reasonCode: str


class ExportVerificationBinding(_StrictModel):
    formatVersion: str
    selectionDigest: str
    requiresSensitiveAcknowledgement: bool


class ExportPreviewResponse(_StrictModel):
    formatVersion: str
    coverageScope: Literal["core_records", "full_records"]
    selectionDigest: str
    selectedDatasets: list[ExportPreviewItem]
    requiredDependencies: list[ExportPreviewItem]
    blockedDatasets: list[ExportBlockedItem]
    estimatesAvailable: bool
    estimatedAtUtc: str | None = None
    showPrivateNotes: bool
    showProviderReferences: bool
    showCommunicationContent: bool
    showUnsentDrafts: bool
    requiresSensitiveAcknowledgement: bool
    disclaimers: list[str]
    warnings: list[str]
    sourceReadOnlyWarning: bool
    verificationBinding: ExportVerificationBinding


class ExportGenerateChallengeRequest(_StrictModel):
    requestKey: str = Field(min_length=16, max_length=128)
    formatVersion: str | None = Field(default=None, max_length=16)
    datasets: list[str] = Field(min_length=1, max_length=64)
    disclosures: ExportDisclosureOptionsBody = Field(default_factory=ExportDisclosureOptionsBody)
    sensitiveAcknowledged: bool = False


class ExportChallengeResponse(_StrictModel):
    challengeId: str
    requestHash: str
    expiresAt: int
    selectionDigest: str | None = None
    reauthUrl: str | None = None


class ExportCreateRequest(_StrictModel):
    requestKey: str = Field(min_length=16, max_length=128)
    formatVersion: str | None = Field(default=None, max_length=16)
    datasets: list[str] = Field(min_length=1, max_length=64)
    disclosures: ExportDisclosureOptionsBody = Field(default_factory=ExportDisclosureOptionsBody)
    sensitiveAcknowledged: bool = False
    expectedSelectionDigest: str | None = Field(default=None, max_length=128)
    recentAuthGrant: str | None = Field(default=None, min_length=16, max_length=4096)
    localConfirmed: bool = False


class ExportDownloadRequest(_StrictModel):
    recentAuthGrant: str | None = Field(default=None, min_length=16, max_length=4096)
    localConfirmed: bool = False


class ExportDatasetOutcomeContract(_StrictModel):
    datasetKey: str
    selectionOrigin: Literal["selected", "required", "excluded"]
    outcomeStatus: str
    rowCount: int | None = None
    reasonCode: str | None = None
    dependencyReasonCode: str | None = None
    warningCount: int


class ExportFinancialSummaryContract(_StrictModel):
    dateCoverageStart: str | None = None
    dateCoverageEnd: str | None = None
    asOfUtc: str
    metrics: dict[str, str]
    caveats: list[str]


class ExportProtectedSummaryContract(_StrictModel):
    isPartial: bool
    snapshotAtUtc: str
    completedAtUtc: str
    coverageScope: str
    formatVersion: str
    warnings: list[str]
    financialSummary: ExportFinancialSummaryContract | None = None
    extraNotes: list[str] = Field(default_factory=list)


class ExportOperationResponse(_StrictModel):
    operationId: str
    supportReference: str
    acceptedVersion: str
    coverageScope: Literal["core_records", "full_records"]
    selectionDigest: str
    lifecycleState: str
    stage: str | None = None
    artifactState: str
    reasonCode: str | None = None
    disclosures: ExportDisclosureOptionsBody
    selectedDatasetCount: int
    includedDatasetCount: int
    failedDatasetCount: int
    totalRowCount: int | None = None
    packageBytes: int | None = None
    snapshotAtUtc: str | None = None
    createdAt: int
    startedAt: int | None = None
    completedAt: int | None = None
    expiresAt: int | None = None
    statusUrl: str
    datasets: list[ExportDatasetOutcomeContract]
    protectedSummary: ExportProtectedSummaryContract | None = None


class ExportOperationListResponse(_StrictModel):
    items: list[ExportOperationResponse]
