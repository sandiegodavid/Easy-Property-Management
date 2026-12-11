"""Disposable pytest-hosted Operator for the two-browser draft takeover check."""

import uvicorn
from fastapi import FastAPI
from fastapi.responses import RedirectResponse

from app.modules.hosted_access.tests.test_handoff import managed_operator
from hosted_browser_server import SyntheticIdentity
from web_smoke_server import packaged_web

pytest_plugins = ("app.modules.hosted_access.tests.test_handoff",)


def test_serve_managed_form(handoffs, tmp_path, monkeypatch):
    cert, key = SyntheticIdentity().certificate(tmp_path)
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
