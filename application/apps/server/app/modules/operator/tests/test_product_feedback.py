import base64
import hashlib
import hmac
import io
import json
from uuid import uuid4

from app.modules.operator.api import product_feedback
from app.platform.actor_context import OperatorActor, operator_actor_scope
from app.platform.testing_client import LocalApiClient
from fastapi import FastAPI


def test_feedback_requires_a_managed_actor_and_authenticates_its_fixed_destination(monkeypatch):
    actor = OperatorActor(str(uuid4()), str(uuid4()))
    key = "a" * 40
    delivery = product_feedback.HostedFeedback(
        "https://script.google.com/macros/s/synthetic/exec", key, "support@example.com"
    )
    requests = []

    def open_google(request, *, timeout):
        assert request.full_url == delivery.url and timeout == 8
        body = json.loads(request.data)
        signed = f"{body['sentAt']}.{body['payload']}".encode()
        assert body["signature"] == hmac.new(key.encode(), signed, hashlib.sha256).hexdigest()
        message = json.loads(body["payload"])
        requests.append(message)
        if len(requests) == 1:
            raise TimeoutError()
        return io.BytesIO(json.dumps({"state": "accepted", "id": message["id"]}).encode())

    class MockTransport:
        open = staticmethod(open_google)

    monkeypatch.setattr(product_feedback, "build_opener", lambda _: MockTransport())
    app = FastAPI()
    app.include_router(product_feedback.product_feedback_router(delivery))
    path = "/api/operator/feedback"
    body = {
        "submissionId": str(uuid4()),
        "category": "issue",
        "message": "=1+1",
        "pageUrl": "https://demo-a.epmdemo.xyz/money?tab=expenses",
        "section": "money",
    }
    with LocalApiClient(app) as client:
        assert client.get(path).json() == {"enabled": False, "inviteRequestUrl": None}
        assert client.post(path, json=body).status_code == 404
        with operator_actor_scope(actor):
            assert client.get(path).json() == {"enabled": True, "inviteRequestUrl": None}
            assert (
                client.post(path, json={**body, "recipient": "unset@example.com"}).status_code
                == 422
            )
            assert (
                client.post(path, json={**body, "pageUrl": "javascript:alert(1)"}).status_code
                == 422
            )
            assert client.post(path, json=body).status_code == 503
            retry = client.post(path, json=body)
            assert retry.status_code == 202
            assert retry.json()["feedbackId"] == requests[0]["id"]
    assert requests[0] == requests[1]
    assert requests[0]["recipient"] == "support@example.com"
    assert requests[0]["message"] == "=1+1"
    assert requests[0]["pageUrl"] == "https://demo-a.epmdemo.xyz/money?tab=expenses"
    assert actor.workspace_id not in json.dumps(requests)
    assert actor.reference not in json.dumps(requests)


def test_invite_request_url_validation_and_actor_gating(monkeypatch):
    valid_form = "https://docs.google.com/forms/d/e/1FAIpQLScExampleFormId/viewform"
    valid_short = "https://forms.gle/AbCdEf123456"

    monkeypatch.setenv("EPM_INVITE_REQUEST_URL", valid_form)
    assert product_feedback.configured_invite_request_url() == valid_form

    monkeypatch.setenv("EPM_INVITE_REQUEST_URL", valid_short)
    assert product_feedback.configured_invite_request_url() == valid_short

    for invalid in (
        "",
        "javascript:alert(1)",
        "http://docs.google.com/forms/d/e/1FAIpQLScExample/viewform",
        "https://evil.example/forms/d/e/123/viewform",
        f"{valid_form}?usp=sf_link",
    ):
        monkeypatch.setenv("EPM_INVITE_REQUEST_URL", invalid)
        assert product_feedback.configured_invite_request_url() is None

    actor = OperatorActor(str(uuid4()), str(uuid4()))
    app = FastAPI()
    app.include_router(
        product_feedback.product_feedback_router(None, invite_request_url=valid_form)
    )
    with LocalApiClient(app) as client:
        assert client.get("/api/operator/feedback").json() == {
            "enabled": False,
            "inviteRequestUrl": None,
        }
        with operator_actor_scope(actor):
            assert client.get("/api/operator/feedback").json() == {
                "enabled": False,
                "inviteRequestUrl": valid_form,
            }


def test_feedback_screenshots_validation_and_delivery(monkeypatch):
    actor = OperatorActor(str(uuid4()), str(uuid4()))
    key = "b" * 40
    delivery = product_feedback.HostedFeedback(
        "https://script.google.com/macros/s/synthetic/exec", key, "support@example.com"
    )
    png_b64 = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"\x00" * 16).decode("ascii")
    jpeg_b64 = base64.b64encode(b"\xff\xd8\xff\xe0" + b"\x00" * 16).decode("ascii")
    webp_b64 = base64.b64encode(b"RIFF\x14\x00\x00\x00WEBP" + b"\x00" * 8).decode("ascii")
    captured = []

    def open_google(request, *, timeout):
        assert timeout == 20
        body = json.loads(request.data)
        message = json.loads(body["payload"])
        captured.append(message)
        return io.BytesIO(json.dumps({"state": "accepted", "id": message["id"]}).encode())

    class MockTransport:
        open = staticmethod(open_google)

    monkeypatch.setattr(product_feedback, "build_opener", lambda _: MockTransport())
    app = FastAPI()
    app.include_router(product_feedback.product_feedback_router(delivery))
    path = "/api/operator/feedback"
    valid_shots = [
        {"filename": "one.png", "contentType": "image/png", "data": png_b64},
        {"filename": "two.jpg", "contentType": "image/jpeg", "data": jpeg_b64},
        {"filename": "three.webp", "contentType": "image/webp", "data": webp_b64},
    ]
    base_body = {
        "submissionId": str(uuid4()),
        "category": "issue",
        "message": "Broken layout",
    }
    with LocalApiClient(app) as client, operator_actor_scope(actor):
        # 4 screenshots rejected (max 3)
        assert (
            client.post(
                path,
                json={**base_body, "screenshots": [*valid_shots, valid_shots[0]]},
            ).status_code
            == 422
        )
        # Mismatched magic bytes rejected
        assert (
            client.post(
                path,
                json={
                    **base_body,
                    "screenshots": [
                        {"filename": "fake.png", "contentType": "image/png", "data": jpeg_b64}
                    ],
                },
            ).status_code
            == 422
        )
        # Valid 3 screenshots accepted
        resp = client.post(path, json={**base_body, "screenshots": valid_shots})
        assert resp.status_code == 202
    assert len(captured) == 1
    assert len(captured[0]["screenshots"]) == 3
    assert [s["filename"] for s in captured[0]["screenshots"]] == [
        "one.png",
        "two.jpg",
        "three.webp",
    ]
