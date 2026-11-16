"""Logging setup for building_height.remote.

Same convention as building_year's logging_utils.py (a sibling project):
one small helper wires up Python's standard logging module with a
consistent format (timestamp, module name, level, message), so every
submodule reports through the same stream instead of scattered print()
calls, and avoids attaching duplicate handlers when called more than
once (e.g. once per pipeline stage).
"""

from __future__ import annotations

import logging


def get_logger(name: str, level: int = logging.INFO) -> logging.Logger:
    """Create or retrieve a configured logger.

    Args:
        name (str): Dotted module name, typically ``__name__`` of the caller.
        level (int): Logging level threshold, e.g. ``logging.INFO``.

    Returns:
        logging.Logger: Logger with a single stream handler attached.
    """
    logger = logging.getLogger(name)
    logger.setLevel(level)
    if not logger.handlers:
        handler = logging.StreamHandler()
        formatter = logging.Formatter(
            fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
        handler.setFormatter(formatter)
        logger.addHandler(handler)
        logger.propagate = False
    return logger
