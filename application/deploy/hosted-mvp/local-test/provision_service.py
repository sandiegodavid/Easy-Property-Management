"""Local Docker worker. Compose owns restarts. Never start from an HTTP request."""

from pathlib import Path
import os
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PublicKey

from provision_controller import CHANNEL, HOST
from app.modules.hosted_admin.infrastructure.provision_channel import Channel
from app.modules.hosted_admin.infrastructure.provision_service import open_worker, supervise

if __name__ == "__main__":
    supervise(
        open_worker(
            Path("/data/admin.sqlite"),
            Path(os.environ["EPM_APPLICATION_DIR"]),
            HOST,
            Channel(HOST.deployment, CHANNEL, 65532),
            sender_key=X25519PublicKey.from_public_bytes(Path("/public/public").read_bytes()),
        )
    )
