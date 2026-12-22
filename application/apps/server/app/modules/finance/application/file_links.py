"""Finance-owned authorization for FILE-001 expense evidence."""

from app.modules.files.application.errors import FileError
from app.modules.files.application.ports import FileLink, FileLinkReader
from app.modules.finance.application.expense_ports import ExpenseFileLinkOperations


class ExpenseFileLinkValidator:
    entity_types = frozenset({"expense"})
    allows_generic_upload = True
    _purposes = frozenset({"receipt", "invoice", "proof_of_payment", "supporting_document"})

    def __init__(self, operations: ExpenseFileLinkOperations, links: FileLinkReader) -> None:
        self.operations = operations
        self.links = links

    def allowed_purposes(self, entity_type: str) -> frozenset[str]:
        return self._purposes

    def validate_create(self, connection, link: FileLink) -> None:
        self._validate_target(connection, link)
        if self.links.active_link_count(connection, link.entity_type, link.entity_id) >= 20:
            raise FileError("An expense may have at most twenty active evidence links.")

    def validate_archive(self, connection, link: FileLink) -> None:
        self._validate_target(connection, link)

    def validate_retained(self, connection, link: FileLink) -> None:
        self._validate_target(connection, link)
        # Retained validation sees the complete, committed aggregate.  Unlike
        # create validation, the prospective link is already part of the
        # count, so only a count *over* the policy limit is corrupt.
        if self.links.active_link_count(connection, link.entity_type, link.entity_id) > 20:
            raise FileError("An expense may have at most twenty active evidence links.")

    def _validate_target(self, connection, link: FileLink) -> None:
        if link.purpose not in self._purposes:
            raise FileError("Unsupported expense evidence purpose.")
        if not self.operations.expense_exists(connection, link.entity_id):
            raise FileError("The linked expense does not exist.")
