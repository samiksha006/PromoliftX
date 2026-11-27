"""Logging: console + optional per-run file. The run id is part of every record."""

from __future__ import annotations

import logging
from pathlib import Path

_FMT = "%(asctime)s %(levelname)-7s %(run_id)s %(name)s: %(message)s"


class _RunIdFilter(logging.Filter):
    def __init__(self, run_id: str) -> None:
        super().__init__()
        self.run_id = run_id

    def filter(self, record: logging.LogRecord) -> bool:
        record.run_id = self.run_id
        return True


def configure_logging(run_id: str = "-", log_file: Path | None = None, level: int = logging.INFO) -> logging.Logger:
    """Configure the ``promolift`` logger (idempotent: replaces previous handlers)."""
    logger = logging.getLogger("promolift")
    logger.setLevel(level)
    for h in list(logger.handlers):
        logger.removeHandler(h)
        h.close()
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    if log_file is not None:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        handlers.append(logging.FileHandler(log_file, encoding="utf-8"))
    for h in handlers:
        h.setFormatter(logging.Formatter(_FMT))
        h.addFilter(_RunIdFilter(run_id))
        logger.addHandler(h)
    logger.propagate = False
    return logger


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(f"promolift.{name}")
