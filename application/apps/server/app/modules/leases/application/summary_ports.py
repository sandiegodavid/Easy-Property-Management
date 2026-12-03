"""Lease-owned current/historical metadata on a caller-owned snapshot."""

from dataclasses import dataclass
from typing import Any, Protocol
from sqlalchemy.sql.selectable import FromClause
from app.platform.context_reads import ContextScope, ReadPage, ReadWindow

LEASE_TENANT_PREVIEW_LIMIT = 10


@dataclass(frozen=True)
class PropertyLeasePage(ReadPage):
    past_start_drafts: dict[str, str]
    latest_drafts: dict[str, str]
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
