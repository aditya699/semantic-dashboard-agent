"""The custom harness: a small tool-use loop, the kind a company builds in-house when it
does not hand every employee Claude Code.

    user message -> model -> tool calls? -> run them as the user -> results -> model -> ...
                                         -> no tool calls: that is the answer

That is the whole agent. The interesting parts are not in the loop: they are in what the
tools refuse to do (``tools.py``, ``semantic/compiler.py``).

Each request is a fresh conversation that carries the user's current dashboard, so
follow-ups work without storing chat transcripts, and every turn starts from the truth.
"""

from __future__ import annotations

import logging
from dataclasses import asdict, dataclass, field

from app.agent.prompts import system_prompt, user_message
from app.agent.tools import TOOLS, Toolbox
from app.dashboards.store import DashboardStore
from app.llm.base import LLM
from app.semantic.layer import SemanticLayer

logger = logging.getLogger(__name__)


@dataclass
class AgentReply:
    reply: str
    steps: list[dict] = field(default_factory=list)
    dashboard_changed: bool = False
    stop_reason: str = "end_turn"
    provider: str = ""
    turns: int = 0


class DashboardAgent:
    def __init__(
        self, llm: LLM, layer: SemanticLayer, store: DashboardStore, max_turns: int = 12
    ) -> None:
        self.llm = llm
        self.layer = layer
        self.store = store
        self.max_turns = max_turns
        self.system = system_prompt(layer.model)

    def chat(self, user_id: str, request: str) -> AgentReply:
        user = self.layer.user(user_id)
        toolbox = Toolbox(self.layer, self.store, user, request=request)
        record = self.store.load(user.id)
        ctx = self.layer.context
        data_range = f"Orders from {ctx.min_date} to {ctx.max_date}. 'Today' is {ctx.max_date}."
        messages: list[dict] = [
            {
                "role": "user",
                "content": user_message(
                    user,
                    record.dashboard.model_dump(mode="json") if record else None,
                    data_range,
                    request,
                ),
            }
        ]

        turn = None
        turns = 0
        for _ in range(self.max_turns):
            turns += 1
            turn = self.llm.create(system=self.system, tools=TOOLS, messages=messages)
            # The assistant content goes back unchanged (thinking blocks included).
            messages.append({"role": "assistant", "content": turn.content})
            if turn.stop_reason != "tool_use":
                break
            results = []
            for block in turn.content:
                if block.type != "tool_use":
                    continue
                ok, output = toolbox.run(block.name, dict(block.input or {}))
                results.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": output,
                        **({} if ok else {"is_error": True}),
                    }
                )
            # All results of one turn go back in one user message.
            messages.append({"role": "user", "content": results})
        else:
            logger.warning("Agent hit max_turns=%s for %s", self.max_turns, user.id)

        assert turn is not None
        reply = "\n".join(b.text for b in turn.content if b.type == "text").strip()
        if turn.stop_reason == "refusal":
            reply = "Claude declined this request. Try rephrasing it."
        elif turn.stop_reason == "tool_use":
            reply = (reply + "\n\n" if reply else "") + "(Stopped: too many steps.)"
        elif not reply:
            reply = "Done."
        steps = [{k: v for k, v in asdict(c).items() if k != "result"} for c in toolbox.calls]
        return AgentReply(
            reply=reply,
            steps=steps,
            dashboard_changed=toolbox.dashboard_changed,
            stop_reason=turn.stop_reason,
            provider=self.llm.name,
            turns=turns,
        )
