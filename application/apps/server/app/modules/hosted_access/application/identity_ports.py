"""H03 private evidence ports; implementations are intentionally unavailable in H03.1."""

from typing import Literal

from pydantic import model_validator

from app.modules.hosted_access.application.identity_evidence import ManagedObservation
from app.platform.hosted_contracts.values import Contract, RequestHash


class VerifiedEmailLink(Contract):
    """Returned only by recognized backend code completion, never browser token input."""

    method: Literal["email_link"] = "email_link"
    managed: ManagedObservation
    reserved_code_hash: RequestHash

    @model_validator(mode="after")
    def recognized_method(self):
        if self.managed.method != self.method:
            raise ValueError("Email completion must retain recognized email-link provenance.")
        return self
