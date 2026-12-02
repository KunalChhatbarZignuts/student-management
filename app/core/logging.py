"""Centralized logging setup for the FastAPI Modular Monolith."""

import logging
import sys


def configure_logging(level: int = logging.INFO) -> None:
    """Configure consistent application-wide logging format."""
    logging.basicConfig(
        level=level,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
        stream=sys.stdout,
    )
