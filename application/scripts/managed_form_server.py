"""Disposable pytest-hosted Operator for the two-browser draft takeover check."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
import uvicorn
from fastapi import FastAPI
from fastapi.responses import RedirectResponse

from app.modules.hosted_access.tests.test_handoff import managed_operator
from web_smoke_server import packaged_web

pytest_plugins = ("app.modules.hosted_access.tests.test_handoff",)


def self_signed_certificate(root: Path) -> tuple[Path, Path]:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "demo.epm.test")])
    certificate = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(datetime.now(UTC) - timedelta(days=1))
        .not_valid_after(datetime.now(UTC) + timedelta(days=1))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName("demo.epm.test")]), False)
        .sign(key, hashes.SHA256())
    )
    cert_path, key_path = root / "certificate.pem", root / "key.pem"
    cert_path.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    key_path.chmod(0o600)
    return cert_path, key_path


def test_serve_managed_form(handoffs, tmp_path, monkeypatch):
    cert, key = self_signed_certificate(tmp_path)
    with managed_operator(handoffs, tmp_path, monkeypatch, packaged_web(tmp_path)) as state:
        app, origin, _, _, _, first, second, _ = state
        sessions = iter([first, second])
        harness = FastAPI(lifespan=app.router.lifespan_context)

        @harness.get("/__test__/ready")
        def ready():
            return {"now": state[4][0]}

        @harness.get("/__test__/admit")
        def admit():
            response = RedirectResponse(f"{origin}/tasks?workflow=task.create")
            response.headers["set-cookie"] = (
                next(sessions)["Cookie"] + "; Path=/; Secure; HttpOnly; SameSite=Lax"
            )
            return response

        harness.mount("/", app)
        uvicorn.run(
            harness,
            host="127.0.0.1",
            port=18750,
            ssl_certfile=str(cert),
            ssl_keyfile=str(key),
            proxy_headers=False,
        )
