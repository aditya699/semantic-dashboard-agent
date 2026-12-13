"""What the Claude client sends, checked against a stub (no network, no key)."""

from types import SimpleNamespace

from app.agent.tools import TOOLS
from app.llm.anthropic_client import FALLBACK_BETA, AnthropicLLM


class Recorder:
    def __init__(self):
        self.kwargs = None

    def create(self, **kwargs):
        self.kwargs = kwargs
        usage = SimpleNamespace(input_tokens=10, output_tokens=5, cache_read_input_tokens=0)
        block = SimpleNamespace(type="text", text="hi")
        return SimpleNamespace(
            content=[block], stop_reason="end_turn", model=kwargs["model"], usage=usage
        )


def make(fallbacks):
    llm = AnthropicLLM(
        model="claude-sonnet-5-5", effort="medium", fallbacks=fallbacks, api_key="test"
    )
    rec = Recorder()
    llm._client = SimpleNamespace(messages=rec, beta=SimpleNamespace(messages=rec))
    return llm, rec


def test_request_shape_with_fallbacks():
    llm, rec = make("default")
    turn = llm.create(system="sys", tools=TOOLS, messages=[{"role": "user", "content": "x"}])
    k = rec.kwargs
    assert k["model"] == "claude-sonnet-5-5"
    assert k["betas"] == [FALLBACK_BETA] and k["fallbacks"] == "default"
    assert k["output_config"] == {"effort": "medium"}
    assert k["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert k["tools"][-1]["cache_control"] == {"type": "ephemeral"}
    assert "cache_control" not in TOOLS[-1]  # the shared list is not mutated
    assert "thinking" not in k and "temperature" not in k
    assert turn.stop_reason == "end_turn" and turn.content[0].text == "hi"


def test_request_without_fallbacks():
    llm, rec = make("")
    llm.create(system="sys", tools=TOOLS, messages=[{"role": "user", "content": "x"}])
    assert "betas" not in rec.kwargs and "fallbacks" not in rec.kwargs
