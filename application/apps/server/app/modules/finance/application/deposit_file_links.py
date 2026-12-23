"""FIN-008 owns authorization for deposit evidence links."""

from app.modules.files.application.errors import FileError
from app.modules.files.application.ports import FileLink, FileLinkReader


class DepositFileLinkValidator:
    entity_types = frozenset(
        {
            "security_deposit_receipt",
            "security_deposit_deduction",
            "security_deposit_refund",
            "security_deposit_settlement",
        }
    )
    allows_generic_upload = True
    _purposes = {
        "security_deposit_receipt": frozenset(
            {"proof_of_deposit", "payment_confirmation", "supporting_document"}
        ),
        "security_deposit_deduction": frozenset(
            {"invoice", "receipt", "estimate", "condition_evidence", "supporting_document"}
        ),
        "security_deposit_refund": frozenset(
            {"proof_of_refund", "payment_confirmation", "supporting_document"}
        ),
        "security_deposit_settlement": frozenset(
            {"settlement_statement", "correspondence", "supporting_document"}
        ),
    }

    def __init__(self, operations, links: FileLinkReader):
        self.operations = operations
        self.links = links

    def allowed_purposes(self, entity_type: str) -> frozenset[str]:
        return self._purposes[entity_type]

    def validate_create(self, connection, link: FileLink):
        self._target(connection, link)
        self._require_draft_deduction(connection, link)
        if self.links.active_link_count(connection, link.entity_type, link.entity_id) >= 20:
            raise FileError(
                "A security-deposit record may have at most twenty active evidence links."
            )

    def validate_archive(self, connection, link: FileLink):
        self._target(connection, link)
        self._require_draft_deduction(connection, link)

    def validate_retained(self, connection, link: FileLink):
        deleted_deduction = (
            link.entity_type == "security_deposit_deduction"
            and link.archived_at is not None
            and link.purpose in self._purposes[link.entity_type]
            and self.operations.deduction_deleted_after_archive(
                connection, link.entity_id, link.archived_at
            )
        )
        if not deleted_deduction:
            self._target(connection, link)
        if self.links.active_link_count(connection, link.entity_type, link.entity_id) > 20:
            raise FileError(
                "A security-deposit record may have at most twenty active evidence links."
            )

    def _require_draft_deduction(self, connection, link: FileLink):
        if link.entity_type != "security_deposit_deduction":
            return
        if self.operations.deduction_settlement_status(connection, link.entity_id) != "draft":
            raise FileError(
                "Deduction evidence can only be changed while its settlement is in draft."
            )

    def _target(self, connection, link):
        if link.purpose not in self._purposes[link.entity_type]:
            raise FileError("Unsupported security-deposit evidence purpose.")
        if not self.operations.exists(connection, link.entity_type, link.entity_id):
            raise FileError("The linked security-deposit record does not exist.")
