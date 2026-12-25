"""Structured console and rotating file logging setup for the Central Controller."""

from __future__ import annotations

import logging
import os
import re
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

_TOKEN_QUERY_RE = re.compile(r"([?&]token=|token=)[^&\s\"']+", re.IGNORECASE)


def _redact_token_str(text: str) -> str:
    return _TOKEN_QUERY_RE.sub(r"\1[REDACTED]", text)


def _redact_args(args: Any) -> Any:
    if isinstance(args, tuple):
        return tuple(_redact_token_str(a) if isinstance(a, str) else a for a in args)
    if isinstance(args, dict):
        return {k: (_redact_token_str(v) if isinstance(v, str) else v) for k, v in args.items()}
    if isinstance(args, str):
        return _redact_token_str(args)
    return args


class TokenRedactionFilter(logging.Filter):
    """Ensure bearer/WebSocket ?token= values never appear in logs (including %-formatted args)."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = _redact_token_str(record.msg)
        if record.args:
            record.args = _redact_args(record.args)
        return True


def _attach_filter_once(target: Any) -> None:
    if not any(isinstance(f, TokenRedactionFilter) for f in getattr(target, "filters", [])):
        target.addFilter(TokenRedactionFilter())


def install_token_redaction_filters() -> None:
    root = logging.getLogger()
    _attach_filter_once(root)
    for h in root.handlers:
        _attach_filter_once(h)
    for logger_name in ("uvicorn", "uvicorn.access", "uvicorn.error", "httpx"):
        lg = logging.getLogger(logger_name)
        _attach_filter_once(lg)
        for h in lg.handlers:
            _attach_filter_once(h)


def setup_logging() -> None:
    level_name = os.getenv("VTW_LOG_LEVEL", "INFO").upper()
    level = getattr(logging, level_name, logging.INFO)
    log_file = Path(os.getenv("VTW_LOG_FILE", "logs/controller.log")).resolve()
    log_file.parent.mkdir(parents=True, exist_ok=True)

    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    stream_handler = logging.StreamHandler(sys.stdout)
    stream_handler.setFormatter(fmt)

    file_handler = RotatingFileHandler(
        log_file, maxBytes=5 * 1024 * 1024, backupCount=5, encoding="utf-8"
    )
    file_handler.setFormatter(fmt)

    root = logging.getLogger()
    root.setLevel(level)
    root.handlers.clear()
    root.addHandler(stream_handler)
    root.addHandler(file_handler)
    install_token_redaction_filters()
