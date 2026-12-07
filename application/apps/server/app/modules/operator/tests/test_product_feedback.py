import json
from uuid import uuid4

from app.modules.operator.api import product_feedback
from app.platform.actor_context import OperatorActor, operator_actor_scope
from app.platform.config import load_local_config
from app.platform.testing_client import LocalApiClient
from fastapi import FastAPI


def test_google_form_url_validation_config_loading_and_actor_gating(tmp_path):
    valid_feedback = "https://docs.google.com/forms/d/e/1FAIpQLScFeedbackFormId/viewform"
    valid_invite = "https://docs.google.com/forms/d/e/1FAIpQLScInviteFormId/viewform"
    valid_short = "https://forms.gle/AbCdEf123456"

    assert product_feedback.validated_google_form_url(valid_feedback) == valid_feedback
    assert product_feedback.validated_google_form_url(valid_short) == valid_short

    for invalid in (
        None,
        "",
        "javascript:alert(1)",
        "http://docs.google.com/forms/d/e/1FAIpQLScExample/viewform",
        "https://evil.example/forms/d/e/123/viewform",
        f"{valid_feedback}?usp=sf_link",
    ):
        assert product_feedback.validated_google_form_url(invalid) is None

    cfg_path = tmp_path / "config.local.json"
    cfg_path.write_text(
        json.dumps(
            {
                "localWorkspacePath": str(tmp_path / "ws"),
                "feedbackFormUrl": valid_feedback,
                "inviteRequestUrl": valid_invite,
            }
        ),
        encoding="utf-8",
    )
    loaded = load_local_config(cfg_path)
    assert loaded.feedback_form_url == valid_feedback
    assert loaded.invite_request_url == valid_invite

    actor = OperatorActor(str(uuid4()), str(uuid4()))
    hosted_app = FastAPI()
    hosted_app.include_router(
        product_feedback.product_feedback_router(
            feedback_form_url=valid_feedback,
            invite_request_url=valid_invite,
            require_actor=True,
        )
    )
    with LocalApiClient(hosted_app) as client:
        assert client.get("/api/operator/feedback").json() == {
            "feedbackFormUrl": None,
            "inviteRequestUrl": None,
        }
        with operator_actor_scope(actor):
            assert client.get("/api/operator/feedback").json() == {
                "feedbackFormUrl": valid_feedback,
                "inviteRequestUrl": valid_invite,
            }

    local_app = FastAPI()
    local_app.include_router(
        product_feedback.product_feedback_router(
            feedback_form_url=valid_feedback,
            invite_request_url=valid_invite,
            require_actor=False,
        )
    )
    with LocalApiClient(local_app) as client:
        assert client.get("/api/operator/feedback").json() == {
            "feedbackFormUrl": valid_feedback,
            "inviteRequestUrl": valid_invite,
        }
