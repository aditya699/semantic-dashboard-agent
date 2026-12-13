"""The one call the agent loop needs from a language model, and the reply it expects.

Both backends return a :class:`Turn`: a list of content blocks (``text`` and
``tool_use``) and a stop reason, the same shape as an Anthropic Messages API response.
So the loop in ``app/agent/harness.py`` cannot tell Claude from the offline fake.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass
class Block:
    """A content block, shaped like the SDK's ``TextBlock`` / ``ToolUseBlock``."""

    type: str
    text: str = ""
    id: str = ""
    name: str = ""
    input: dict = field(default_factory=dict)


@dataclass
class Turn:
    content: list[Any]  # SDK blocks from Claude, or Block from the fake
    stop_reason: str
    model: str = ""
    usage: dict = field(default_factory=dict)


class LLM(Protocol):
    name: str

    def create(self, *, system: str, tools: list[dict], messages: list[dict]) -> Turn:
        """One model turn for the conversation so far."""
        ...
