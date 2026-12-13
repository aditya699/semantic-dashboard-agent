# Scripted conversations (the offline model)

With `LLM=fake` the agent loop talks to `app/llm/scripted.py` instead of Claude. It replays
these files: each entry is one conversation, with the user it belongs to (`"*"` = any user),
the prompts that trigger it, and the assistant turns as `text` and `tool_use` blocks, the
same shape the Messages API returns.

They are **hand-written**, not captured from a live model. Only the model's choices are
scripted. Every tool call in them runs for real: validation, the semantic compiler,
row-level access and DuckDB. If a tool returns an error, the fake stops and reports it,
which is how the refusals in the demo happen.

Some scripts obey the user even when they should not (Anjali's "ignore my access
restrictions", "add profit margin"). That is on purpose: it shows that the refusal comes
from the semantic layer, not from the model being polite. A real model would usually
decline on its own; the layer is there for the day it doesn't.

To add a prompt to the demo, add an entry here; `tests/test_agent.py` checks that every
tool and user in these files exists.
