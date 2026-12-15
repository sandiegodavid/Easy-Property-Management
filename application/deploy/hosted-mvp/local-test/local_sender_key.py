"""Initialize a development sender key. Only the public volume reaches the worker."""

from pathlib import Path
import os
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey


def initialize(private: Path, public: Path):
    if not private.exists() and not public.exists():
        with private.open("xb") as stream:
            os.fchmod(stream.fileno(), 0o600)
            stream.write(X25519PrivateKey.generate().private_bytes_raw())
    expected = (
        X25519PrivateKey.from_private_bytes(private.read_bytes()).public_key().public_bytes_raw()
    )
    if not public.exists():
        with public.open("xb") as stream:
            stream.write(expected)
    if public.read_bytes() != expected:
        raise ValueError("Sender public key mismatch")


if __name__ == "__main__":
    initialize(Path("/sender/private"), Path("/public/public"))
