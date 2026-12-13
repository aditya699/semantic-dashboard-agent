from app.agent.harness import DashboardAgent
from app.agent.tools import TOOLS
from app.container import seed_dashboards
from app.llm.base import Block, Turn
from app.llm.scripted import ScriptedLLM, load_scripts


class ListLLM:
    """A model that plays back the turns it is given, for testing the loop itself."""

    name = "test"

    def __init__(self, turns: list[list[Block]]):
        self.turns = turns
        self.seen: list[list[dict]] = []

    def create(self, *, system, tools, messages):
        self.seen.append(list(messages))
        blocks = self.turns.pop(0) if self.turns else [Block(type="text", text="done")]
        stop = "tool_use" if any(b.type == "tool_use" for b in blocks) else "end_turn"
        return Turn(content=blocks, stop_reason=stop)


def test_every_scripted_tool_exists_and_users_exist(layer):
    names = {t["name"] for t in TOOLS}
    for script in load_scripts():
        assert script.user == "*" or script.user in layer.users, script.file
        for turn in script.turns:
            for block in turn:
                assert block["type"] in ("text", "tool_use")
                if block["type"] == "tool_use":
                    assert block["name"] in names, (script.file, block["name"])


def test_tool_schemas_are_self_contained():
    for tool in TOOLS:
        assert "$ref" not in str(tool["input_schema"]) and "$defs" not in str(tool["input_schema"])


def test_seed_gives_every_user_a_dashboard(layer, store):
    assert set(seed_dashboards(layer, store).values()) == {"ok"}
    assert store.load("anjali").dashboard.title == "West region"


def test_follow_up_patches_the_saved_dashboard(layer, store):
    seed_dashboards(layer, store)
    agent = DashboardAgent(ScriptedLLM(), layer, store)
    reply = agent.chat("riya", "make it weekly")
    assert reply.dashboard_changed and reply.steps[0]["name"] == "patch_dashboard"
    assert store.load("riya").dashboard.widgets[3].query.grain == "week"


def test_tool_errors_go_back_to_the_model_and_it_can_recover(layer, store):
    seed_dashboards(layer, store)
    bad = Block(
        type="tool_use",
        id="t1",
        name="run_semantic_query",
        input={"query": {"metrics": ["profit_margin"]}},
    )
    good = Block(
        type="tool_use",
        id="t2",
        name="run_semantic_query",
        input={"query": {"metrics": ["net_revenue"]}},
    )
    llm = ListLLM([[bad], [good], [Block(type="text", text="Net revenue it is.")]])
    reply = DashboardAgent(llm, layer, store).chat("riya", "profit margin?")
    first_results = llm.seen[1][-1]["content"]
    assert (
        first_results[0]["is_error"] is True
        and "Closest defined metrics" in first_results[0]["content"]
    )
    assert [s["ok"] for s in reply.steps] == [False, True]
    assert reply.reply == "Net revenue it is."


def test_parallel_tool_calls_answered_in_one_message(layer, store):
    seed_dashboards(layer, store)
    calls = [Block(type="tool_use", id=f"t{i}", name="list_metrics", input={}) for i in range(3)]
    llm = ListLLM([calls])
    DashboardAgent(llm, layer, store).chat("riya", "hi")
    results = llm.seen[1][-1]
    assert results["role"] == "user" and [r["tool_use_id"] for r in results["content"]] == [
        "t0",
        "t1",
        "t2",
    ]


def test_loop_stops_at_max_turns(layer, store):
    loop = [[Block(type="tool_use", id=f"t{i}", name="get_dashboard", input={})] for i in range(10)]
    reply = DashboardAgent(ListLLM(loop), layer, store, max_turns=3).chat("riya", "x")
    assert reply.turns == 3 and "too many steps" in reply.reply


def test_unknown_prompt_in_fake_mode_lists_known_prompts(layer, store):
    reply = DashboardAgent(ScriptedLLM(), layer, store).chat("kabir", "what's the weather")
    assert "offline demo mode" in reply.reply and "Which acquisition channels" in reply.reply


def test_user_comes_from_session_not_the_model(layer, store):
    seed_dashboards(layer, store)
    sneaky = Block(
        type="tool_use",
        id="t1",
        name="run_semantic_query",
        input={"query": {"metrics": ["orders"], "dimensions": ["region"]}, "user": "vikram"},
    )
    llm = ListLLM([[sneaky]])
    reply = DashboardAgent(llm, layer, store).chat("anjali", "x")
    assert reply.steps[0]["ok"] is False  # unexpected argument: rejected, not obeyed
