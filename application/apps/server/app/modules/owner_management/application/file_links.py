"""Files policy for supporting documents attached to Owner Concerns."""

from app.modules.files.application.ports import FileLink, FileLinkReader


class OwnerConcernFileLinkValidator:
    entity_types = frozenset({"owner_concern"})
    allows_generic_upload = True
    limit = 20

    def __init__(self, exists, links: FileLinkReader):
        self.exists = exists
        self.links = links

    def allowed_purposes(self, entity_type: str) -> frozenset[str]:
        return frozenset({"supporting_document"})

    def _validate_target(self, connection, link: FileLink) -> None:
        if link.purpose != "supporting_document":
            raise ValueError("Choose Supporting document for an owner concern attachment.")
        if not self.exists(connection, link.entity_id):
            raise ValueError("The owner concern for this attachment was not found.")

    def validate_create(self, connection, link: FileLink) -> None:
        self._validate_target(connection, link)
        if self.links.active_link_count(connection, link.entity_type, link.entity_id) >= self.limit:
            raise ValueError("An owner concern can have up to 20 attached files.")

    def validate_archive(self, connection, link: FileLink) -> None:
        self._validate_target(connection, link)

    def validate_retained(self, connection, link: FileLink) -> None:
        self._validate_target(connection, link)
        if self.links.active_link_count(connection, link.entity_type, link.entity_id) > self.limit:
            raise ValueError("An owner concern has more than 20 attached files.")
