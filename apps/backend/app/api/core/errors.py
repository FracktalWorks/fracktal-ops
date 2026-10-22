"""Server errors that don't leak internals (H2, 2026-10-22 audit).

Routes used to answer an unexpected failure with
``HTTPException(500, f"Failed to X: {str(e)}")`` -- sending the raw exception
text (database errors, file paths, library messages) to whoever called. Call
``raise server_error(500, "Failed to X")`` from inside the ``except`` block
instead: the full exception and stack trace go to the log (and Sentry, via its
logging integration), and the caller gets a fixed message.
"""

import logging

from fastapi import HTTPException

logger = logging.getLogger("uvicorn")


def server_error(status_code: int, message: str) -> HTTPException:
    """Log the exception being handled; return a response without its text.

    Must be called inside an ``except`` block so the traceback is captured.
    """
    logger.exception(message)
    return HTTPException(status_code=status_code, detail=f"{message}. Please try again.")
