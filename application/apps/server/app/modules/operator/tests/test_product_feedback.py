from uuid import uuid4

from app.modules.operator.api import product_feedback
from app.platform.actor_context import OperatorActor, operator_actor_scope
from app.platform.testing_client import LocalApiClient
from fastapi import FastAPI


def test_google_form_url_validation_and_actor_gating(monkeypatch):
    valid_feedback = "https://docs.google.com/forms/d/e/1FAIpQLScFeedbackFormId/viewform"
    valid_invite = "https://docs.google.com/forms/d/e/1FAIpQLScInviteFormId/viewform"
    valid_short = "https://forms.gle/AbCdEf123456"

    monkeypatch.setenv("EPM_FEEDBACK_FORM_URL", valid_feedback)
    assert product_feedback.configured_feedback_form_url() == valid_feedback

    monkeypatch.setenv("EPM_INVITE_REQUEST_URL", valid_short)
    assert product_feedback.configured_invite_request_url() == valid_short

    for invalid in (
        "",
        "javascript:alert(1)",
        "http://docs.google.com/forms/d/e/1FAIpQLScExample/viewform",
        "https://evil.example/forms/d/e/123/viewform",
        f"{valid_feedback}?usp=sf_link",
    ):
        monkeypatch.setenv("EPM_FEEDBACK_FORM_URL", invalid)
        monkeypatch.setenv("EPM_INVITE_REQUEST_URL", invalid)
        assert product_feedback.configured_feedback_form_url() is None
        assert product_feedback.configured_invite_request_url() is None

    actor = OperatorActor(str(uuid4()), str(uuid4()))
    app = FastAPI()
    app.include_router(
        product_feedback.product_feedback_router(
            feedback_form_url=valid_feedback,
            invite_request_url=valid_invite,
        )
    )
    with LocalApiClient(app) as client:
        assert client.get("/api/operator/feedback").json() == {
            "feedbackFormUrl": None,
            "inviteRequestUrl": None,
        }
        with operator_actor_scope(actor):
            assert client.get("/api/operator/feedback").json() == {
                "feedbackFormUrl": valid_feedback,
                "inviteRequestUrl": valid_invite,
            }
