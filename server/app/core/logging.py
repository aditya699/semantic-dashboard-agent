"""One place to configure logging for the API, the CLI and the MCP server."""

from __future__ import annotations

import logging
import sys


def setup_logging(level: str = "INFO") -> None:
    # stderr, never stdout: the MCP server speaks its protocol on stdout.
    logging.basicConfig(
        level=level.upper(),
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
        stream=sys.stderr,
    )
