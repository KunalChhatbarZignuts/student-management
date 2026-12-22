"""Unit tests for Pydantic Logfire configuration and FastAPI/SQLAlchemy instrumentation."""

from unittest.mock import patch

import logfire
from fastapi import FastAPI
from sqlalchemy import create_engine


def test_logfire_configure_and_instrument_fastapi_and_sqlalchemy():
    test_app = FastAPI()
    test_engine = create_engine("sqlite://")

    with (
        patch.object(logfire, "configure") as mock_cfg,
        patch.object(logfire, "instrument_fastapi") as mock_fastapi,
        patch.object(logfire, "instrument_sqlalchemy") as mock_sa,
    ):
        logfire.configure(
            token=None,
            service_name="student-management-api",
            send_to_logfire="if-token-present",
        )
        logfire.instrument_fastapi(test_app)
        logfire.instrument_sqlalchemy(engine=test_engine)

    mock_cfg.assert_called_once_with(
        token=None,
        service_name="student-management-api",
        send_to_logfire="if-token-present",
    )
    mock_fastapi.assert_called_once_with(test_app)
    mock_sa.assert_called_once_with(engine=test_engine)
