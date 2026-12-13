"""The offline stand-in for Claude: replays scripted turns from ``app/llm/scripted/*.json``.

Each script is one conversation the demo knows: a user, the prompts that trigger it,
and the assistant turns, written by hand in the same shape the Messages API returns
(``text`` and ``tool_use`` blocks). They were **not** captured from a live model.

What is real in fake mode: every tool call in a script runs for real, through the same
harness, validation, semantic compiler, row-level access and DuckDB as with Claude. If a
tool returns an error (an undefined metric, a region the user cannot see), the fake stops
the script and reports the error, the way a careful model would, instead of pretending
the next scripted step worked.

What is not: the choice of tool calls. For a prompt with no script, the fake says so
and lists the prompts it knows.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from app.llm.base import Block, Turn

SCRIPTS_DIR = Path(__file__).parent / "scripted"
USER_TAG = re.compile(r'<user id="([^"]+)"')
REQUEST_TAG = re.compile(r"<request>\s*(.*?)\s*</request>", re.S)


def normalise(text: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9% ]+", " ", text.lower()).split())


@dataclass
class Script:
    user: str  # a user id, or "*" for any user
    prompts: list[str]
    turns: list[list[dict]]
    file: str


def load_scripts(folder: Path = SCRIPTS_DIR) -> list[Script]:
    scripts = []
    for path in sorted(folder.glob("*.json")):
        for item in json.loads(path.read_text("utf-8")):
            scripts.append(Script(item["user"], item["prompts"], item["turns"], path.name))
    return scripts


def _text(content: object) -> str:
    if isinstance(content, str):
        return content
    parts = []
    for block in content:  # type: ignore[union-attr]
        if isinstance(block, dict) and block.get("type") == "text":
            parts.append(block["text"])
    return "\n".join(parts)


class ScriptedLLM:
    name = "fake"
    model = "scripted"

    def __init__(self, scripts: list[Script] | None = None) -> None:
        self.scripts = scripts if scripts is not None else load_scripts()
        self._ids = 0

    def find(self, user: str, request: str) -> Script | None:
        wanted = normalise(request)
        for scope in (user, "*"):
            for script in self.scripts:
                if script.user == scope and wanted in {normalise(p) for p in script.prompts}:
                    return script
        return None

    def prompts_for(self, user: str) -> list[str]:
        """The first prompt of every script this user can trigger (for suggestions)."""
        own = [s.prompts[0] for s in self.scripts if s.user == user]
        shared = [s.prompts[0] for s in self.scripts if s.user == "*"]
        return own + shared

    def create(self, *, system: str, tools: list[dict], messages: list[dict]) -> Turn:
        first = _text(messages[0]["content"])
        user = (USER_TAG.search(first) or [None, ""])[1]
        match = REQUEST_TAG.search(first)
        request = match.group(1) if match else first
        script = self.find(user, request)

        if script is None:
            known = "\n".join(f"- {p}" for p in self.prompts_for(user))
            return self._say(
                "I'm running in offline demo mode (LLM=fake), so I can only replay scripted "
                f"conversations. Try one of these:\n{known}\n\nSet LLM=anthropic in "
                "server/.env to let Claude answer anything."
            )

        # Stop at the first tool error, and say what it was.
        last = messages[-1]
        if last["role"] == "user" and isinstance(last["content"], list):
            errors = [b for b in last["content"] if isinstance(b, dict) and b.get("is_error")]
            if errors:
                return self._say(
                    "I couldn't do that through the semantic layer.\n\n" + errors[0]["content"]
                )

        turn_index = sum(1 for m in messages if m["role"] == "assistant")
        if turn_index >= len(script.turns):
            return self._say("Done.")
        blocks = []
        for raw in script.turns[turn_index]:
            if raw["type"] == "tool_use":
                self._ids += 1
                blocks.append(
                    Block(
                        type="tool_use",
                        id=f"toolu_fake_{self._ids:04d}",
                        name=raw["name"],
                        input=raw.get("input", {}),
                    )
                )
            else:
                blocks.append(Block(type="text", text=raw["text"]))
        stop = "tool_use" if any(b.type == "tool_use" for b in blocks) else "end_turn"
        return Turn(content=blocks, stop_reason=stop, model=self.model)

    @staticmethod
    def _say(text: str) -> Turn:
        return Turn(
            content=[Block(type="text", text=text)], stop_reason="end_turn", model="scripted"
        )
