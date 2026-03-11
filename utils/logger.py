from __future__ import annotations

import logging
import sys
from typing import Optional


_LOGGER_CACHE: dict[str, logging.Logger] = {}


def get_logger(name: str, level: int | str = logging.INFO) -> logging.Logger:
    """
    Return a shared logger with a simple, readable format:
    [INFO] message
    """
    if name in _LOGGER_CACHE:
        return _LOGGER_CACHE[name]

    logger = logging.getLogger(name)
    if isinstance(level, str):
        level = getattr(logging, level.upper(), logging.INFO)
    logger.setLevel(level)
    logger.propagate = False

    if not logger.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setLevel(level)
        formatter = logging.Formatter("[%(levelname)s] %(message)s")
        handler.setFormatter(formatter)
        logger.addHandler(handler)

    _LOGGER_CACHE[name] = logger
    return logger

