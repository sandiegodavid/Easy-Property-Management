"""Latest nightly assessment result in the Operator's protected control directory."""

from collections.abc import Callable
import os
from pathlib import Path
import stat
from tempfile import NamedTemporaryFile
from uuid import UUID

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StrictInt,
    ValidationError,
    model_validator,
)
from sqlalchemy.exc import SQLAlchemyError

from app.modules.finance.application.late_fee_ports import (
    NightlyAssessmentAttempt,
    NightlyAssessmentOutcome,
)

MAX_STATUS_BYTES = 1024
STATUS_FILENAME = "nightly-late-fee-assessment.json"


class _StatusRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    workspace_id: UUID
    source_generation: StrictInt = Field(ge=1)
    cutoff: AwareDatetime
    completed_at: AwareDatetime
    outcome: NightlyAssessmentOutcome

    @model_validator(mode="after")
    def validate_times(self):
        if self.completed_at < self.cutoff:
            raise ValueError("Completion precedes the assessment cutoff.")
        return self


class NightlyAssessmentStatusStore:
    def __init__(
        self,
        control: Path,
        *,
        workspace_id: str,
        source_generation: int,
        is_current_source: Callable[[], bool],
    ):
        self.path = control / STATUS_FILENAME
        self.workspace_id = UUID(workspace_id)
        self.source_generation = source_generation
        self.is_current_source = is_current_source

    def _read_record(self) -> _StatusRecord | None:
        try:
            fd = os.open(self.path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, "rb") as stream:
                info = os.fstat(stream.fileno())
                if (
                    not stat.S_ISREG(info.st_mode)
                    or info.st_uid != os.geteuid()
                    or info.st_nlink != 1
                    or info.st_mode & 0o077
                    or info.st_size > MAX_STATUS_BYTES
                ):
                    return None
                content = stream.read(MAX_STATUS_BYTES + 1)
            if len(content) > MAX_STATUS_BYTES:
                return None
            return _StatusRecord.model_validate_json(content)
        except OSError, ValidationError:
            return None

    def read(self) -> NightlyAssessmentAttempt | None:
        record = self._read_record()
        if (
            record is None
            or record.workspace_id != self.workspace_id
            or record.source_generation != self.source_generation
        ):
            return None
        try:
            if not self.is_current_source():
                return None
        except OSError, ValueError, RuntimeError, SQLAlchemyError:
            return None
        return NightlyAssessmentAttempt(record.cutoff, record.completed_at, record.outcome)

    def publish(self, attempt: NightlyAssessmentAttempt) -> None:
        record = _StatusRecord(
            workspace_id=self.workspace_id,
            source_generation=self.source_generation,
            cutoff=attempt.cutoff,
            completed_at=attempt.completed_at,
            outcome=attempt.outcome,
        )
        if not self.is_current_source():
            return
        previous = self._read_record()
        if previous is not None and previous.workspace_id == self.workspace_id:
            if (previous.source_generation, previous.cutoff, previous.completed_at) > (
                record.source_generation,
                record.cutoff,
                record.completed_at,
            ):
                return

        temporary = None
        try:
            with NamedTemporaryFile(
                dir=self.path.parent, prefix=".nightly-assessment-", delete=False
            ) as stream:
                temporary = Path(stream.name)
                stream.write(record.model_dump_json().encode("utf-8"))
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.path)
            directory = os.open(self.path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
