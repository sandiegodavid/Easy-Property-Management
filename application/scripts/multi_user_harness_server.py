"""Disposable pytest-hosted multi-user Operator server for SEC-002 Playwright E2E."""

from __future__ import annotations

import os
from pathlib import Path

import uvicorn

from app.modules.hosted_access.infrastructure.dev_team_harness import (
    HARNESS_OPT_IN_ENV,
    HARNESS_ORIGIN,
    assert_non_production_harness_allowed,
    multi_user_fixture_harness,
)
from managed_form_server import self_signed_certificate

APPLICATION = Path(__file__).resolve().parents[1]
WEB_DIST = APPLICATION / "apps" / "web" / "dist"


def test_serve_multi_user_harness(tmp_path):
    os.environ.setdefault(HARNESS_OPT_IN_ENV, "1")
    assert_non_production_harness_allowed()
    if not (WEB_DIST / "index.html").is_file():
        raise RuntimeError(
            f"Built web bundle not found at {WEB_DIST}. Run `npm run build` in application/ first."
        )
    cert, key = self_signed_certificate(tmp_path)
    with multi_user_fixture_harness(
        tmp_path,
        web_build_path=WEB_DIST,
        origin=HARNESS_ORIGIN,
    ) as state:
        uvicorn.run(
            state.app,
            host="127.0.0.1",
            port=18751,
            ssl_certfile=str(cert),
            ssl_keyfile=str(key),
            proxy_headers=False,
        )
