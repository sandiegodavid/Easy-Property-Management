"""Regression tests for local verification tokens and upload replay rollback."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.modules.files.application.errors import FileError
from app.modules.files.application.service import FileService
from app.modules.files.application.verification import FileStorageVerificationService


class _FakeVerificationUoW:
    def __init__(self) -> None:
        self.resolved = 0

    def files_for_verification(self):
        return []

    def record_cleanup_resolved(self, _correlation: str, *, started_at: str):
        self.resolved += 1


def test_verification_keeps_local_orphans_and_rejects_continuation_tokens():
    uow = _FakeVerificationUoW()
    uow.outstanding_cleanup_attentions = lambda: [{"publicationId": "pending"}]
    verifier = FileStorageVerificationService(
        uow,
        {"local": SimpleNamespace(reconcile=lambda _: {"orphaned": ["x"]})},
    )
    for token in ("", "e30", "invalid"):
        with pytest.raises(FileError):
            verifier.verify(continuation=token)
    result = verifier.verify()
    assert result["scanComplete"] and not result["complete"]
    assert result["continuation"] is None
    assert result["reconciliation"]["local"]["orphaned"] == 1
    assert result["cleanupAttention"]["outstanding"] == 1
    assert uow.resolved == 0


def test_upload_replay_rollback_failure_does_not_double_rollback_and_records_cleanup_attention(
    tmp_path: Path,
):
    rollback_calls = 0
    attention_recorded: list[object] = []

    class _FailingRollbackPublication:
        publication_id = "pub-1"
        storage_provider = "local"
        storage_state = "available"
        content_sha256 = "2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824"
        size_bytes = 5
        local_relative_path = "objects/aa/bb"
        provider_etag = None

        def rollback(self):
            nonlocal rollback_calls
            rollback_calls += 1
            raise OSError("transient unlink failure")

        def commit(self):
            raise AssertionError("commit must not be called on replay")

    class _FakeStore:
        def store(self, *_args, **_kwargs):
            return _FailingRollbackPublication()

    class _FakeExistingReceipt:
        def replay(self, _action, _request):
            return {"id": "existing-file-id", "replayed": True}

    class _FakeTx:
        def operation_by_key(self, _key):
            return _FakeExistingReceipt()

    class _FakeUoW:
        def command_receipt(self, **_kwargs):
            return None

        def command(self, fn):
            return fn(_FakeTx())

    class _FakeValidator:
        entity_types = ("property",)
        allows_generic_upload = True

        def validate_create(self, *_args, **_kwargs):
            return None

        def validate_retained(self, *_args, **_kwargs):
            return None

    svc = FileService(
        SimpleNamespace(),
        _FakeStore(),
        _FakeUoW(),
        link_validators=(_FakeValidator(),),
    )
    svc._try_record_cleanup_attention = lambda err, corr: attention_recorded.append((err, corr))

    src = tmp_path / "front.png"
    src.write_bytes(b"hello")
    result = svc.upload(
        entity_type="property",
        entity_id=str(uuid4()),
        purpose="photo",
        original_name="front.png",
        media_type="image/png",
        source=src,
        idempotency_key=str(uuid4()),
    )
    assert result == {"id": "existing-file-id", "replayed": True}
    assert rollback_calls == 1
    assert len(attention_recorded) == 1
