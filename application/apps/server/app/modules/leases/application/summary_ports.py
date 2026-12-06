"""Lease-owned current/historical metadata on a caller-owned snapshot."""

from dataclasses import dataclass
from typing import Any, Protocol
from sqlalchemy.sql.selectable import FromClause
from app.platform.context_reads import ContextScope, ReadPage, ReadWindow

LEASE_TENANT_PREVIEW_LIMIT = 10
LEASE_DRAFT_PREVIEW_LIMIT = 3


@dataclass(frozen=True)
class LeaseDraftCandidate:
    id: str
    contract_starts_on: str
    contract_ends_on: str | None
    created_at: str


@dataclass(frozen=True)
class RentalDraftCandidates:
    total: int
    items: list[LeaseDraftCandidate]


@dataclass(frozen=True)
class PropertyLeasePage(ReadPage):
    draft_candidates: dict[str, RentalDraftCandidates]
    vacancy_leases: dict[str, str]


class LeaseSummaryReader(Protocol):
    def page(
        self,
        connection: Any,
        scope: ContextScope,
        window: ReadWindow,
        *,
        property_id: str | None = None,
    ) -> ReadPage: ...
    def references(self, properties: FromClause) -> FromClause: ...
