"""Initialize a development sender key. Only the public volume reaches the worker."""

from pathlib import Path
import os
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey


def _atomic_write(path: Path, data: bytes, *, mode: int) -> None:
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def initialize(private: Path, public: Path):
    if not private.exists() and not public.exists():
        _atomic_write(private, X25519PrivateKey.generate().private_bytes_raw(), mode=0o600)
    expected = (
        X25519PrivateKey.from_private_bytes(private.read_bytes()).public_key().public_bytes_raw()
    )
    if not public.exists():
        _atomic_write(public, expected, mode=0o644)
    if public.read_bytes() != expected:
        raise ValueError("Sender public key mismatch")


if __name__ == "__main__":
    initialize(Path("/sender/private"), Path("/public/public"))
