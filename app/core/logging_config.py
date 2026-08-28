"""
Structured-ish logging setup for the app.

Kept intentionally simple (stdlib `logging`, no external deps): a single
call to `setup_logging()` from `main.py` configures a consistent format for
every module that does `logging.getLogger(__name__)`.

If this later needs to ship to a log aggregator (ELK, CloudWatch, etc.),
only this file needs to change — callers everywhere else just keep using
`logging.getLogger(__name__)` as normal.
"""

import logging
import os

LOG_FORMAT = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"


def setup_logging() -> None:
    level_name = os.environ.get("LOG_LEVEL", "INFO").upper()
    level = getattr(logging, level_name, logging.INFO)

    logging.basicConfig(level=level, format=LOG_FORMAT)

    # Quiet down noisy third-party loggers unless explicitly debugging.
    if level > logging.DEBUG:
        logging.getLogger("httpx").setLevel(logging.WARNING)
        logging.getLogger("httpcore").setLevel(logging.WARNING)
        logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
