"""Chat layer: orchestration, tools, provider plumbing and the endpoint. No network: the
fake provider stands in for the LLM, and SDK clients are replaced where errors are tested."""

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from ffproj.advisor import chat, llm
from ffproj.advisor.llm import ToolCall, Turn
from ffproj.api.main import app, get_service
from ffproj.api.service import Service
from ffproj.config import get_settings
from tests.test_api import AdvisorFakeService


@pytest.fixture
def fast_sims(monkeypatch):
    monkeypatch.setattr(get_settings(), "advisor_sims", 1500)


@pytest.fixture
def tools(fast_sims):
    return chat.AdvisorTools(AdvisorFakeService(), "T0")


class Scripted:
    """A provider that returns prepared turns and records what it was asked."""
    name, model = "scripted", "scripted-1"

    def __init__(self, *turns):
        self.turns, self.seen = list(turns), []

    def generate(self, system, history, tools, allow_tools=True):
        self.seen.append({"history": [dict(h) for h in history], "allow_tools": allow_tools,
                          "system": system})
        return self.turns.pop(0)


# ----------------------------------------------------------------- orchestration
def test_fake_provider_answers_with_the_advisors_numbers(tools):
    fake = llm.FakeProvider()
    r = chat.answer(fake, tools, "Who should I start this week?")
    assert fake.calls == 2
    assert r["tools_used"] == [{"name": "get_recommendations", "args": {"section": "start_sit"}}]
    assert "Start a_rb3" in r["reply"] and "a_wr3" in r["reply"]


def test_question_without_tools_is_one_call(tools):
    fake = llm.FakeProvider()
    r = chat.answer(fake, tools, "hi there")
    assert fake.calls == 1 and r["tools_used"] == []


def test_at_most_two_calls_and_every_tool_call_gets_a_result(tools):
    calls = [ToolCall("get_playoff_odds", {}, f"c{i}") for i in range(6)]
    p = Scripted(Turn("", calls), Turn("done"))
    r = chat.answer(p, tools, "odds?", history=[{"role": "user", "content": "earlier"},
                                                 {"role": "assistant", "content": "reply"}])
    assert r["reply"] == "done" and len(p.seen) == 2
    assert len(r["tools_used"]) == chat.MAX_TOOL_CALLS
    results = p.seen[1]["history"][-1]["results"]
    assert len(results) == 6 and "error" in results[-1][1]
    assert p.seen[0]["allow_tools"] and not p.seen[1]["allow_tools"]
    assert [h["role"] for h in p.seen[0]["history"]] == ["user", "assistant", "user"]


def test_system_prompt_has_the_summary_and_ground_rules(tools):
    s = chat.system_prompt(tools)
    assert "Never invent stats" in s and "a_rb3" in s and "Team T0" in s
    assert "Scoring:" not in s  # no notes: the league matches its projections


def test_system_prompt_names_the_platform_format_and_scoring_gaps(tools):
    lg = tools.ctx.league
    lg.key, lg.scoring_format = "espn:123", "half~pass_td:2"
    lg.notes = ["First downs aren't in the projections."]
    s = chat.system_prompt(tools)
    assert "one of 4 teams in a half PPR ESPN league" in s
    assert "Scoring: half PPR, with passing TDs +2. The projections already count this." in s
    assert "First downs aren't in the projections." in s


def test_numbers_given_to_the_model_have_one_decimal(tools):
    import re

    assert chat.tidy({"a": 136.0349, "b": [2.25, 3], "c": "44%", "d": None}) == {
        "a": 136.0, "b": [2.2, 3], "c": "44%", "d": None}
    summary = chat.compact_report(tools.report())
    assert not re.search(r"\d\.\d{2,}", str(summary)), summary
    assert not re.search(r"\d\.\d{2,}", str(tools.run("get_player", {"name": "a_rb3"})))


# ----------------------------------------------------------------- tools
def test_compare_players(tools):
    r = tools.compare_players("a_rb3", "a_wr3")
    assert r["week"] == 3 and r["chance_a_outscores_b"].endswith("%")
    assert int(r["chance_a_outscores_b"][:-1]) > 50  # 14-point RB vs 4-point WR


def test_compare_players_explains_a_player_who_wont_play(tools):
    r = tools.compare_players("a_inj", "a_rb3")
    assert "won't play" in r["error"] and "IR" in r["error"]


def test_evaluate_trade(tools):
    r = tools.evaluate_trade(["a_rb2"], ["b_wr3"])
    assert set(r) >= {"you", "them", "they_would_likely_accept"}
    assert r["you"]["title_odds"] and r["them"]["team"] == "Team T1"


@pytest.mark.parametrize("give,get,msg", [
    (["b_wr1"], ["a_rb1"], "isn't on your team"),
    (["a_rb1"], ["b_wr1", "c_wr1"], "one other team"),
    (["a_rb1"], ["f_rb"], "another team's roster"),
    (["zzz nobody"], ["b_wr1"], "no player matching"),
])
def test_evaluate_trade_rejects_impossible_trades(tools, give, get, msg):
    assert msg in tools.run("evaluate_trade", {"give": give, "get": get})["error"]


def test_get_player_and_odds(tools):
    p = tools.get_player("star")  # injured, no projection: found via the context
    assert p["rostered_by"] == "free agent" and p["injury_status"] == "IR"
    assert p["season_form"].startswith("20.0 pts/game")
    odds = tools.get_playoff_odds()
    assert sum(t["mine"] for t in odds["teams"]) == 1


def test_unknown_tool_and_bad_arguments_are_errors_not_crashes(tools):
    assert "unknown tool" in tools.run("delete_league", {})["error"]
    assert "bad arguments" in tools.run("get_player", {"nam": "x"})["error"]
    assert "section must be" in tools.run("get_recommendations", {"section": "x"})["error"]


# ----------------------------------------------------------------- providers
def test_get_provider_needs_a_key():
    st = SimpleNamespace(llm_provider="gemini", gemini_api_key="", gemini_model="",
                         anthropic_api_key="", anthropic_model="")
    with pytest.raises(llm.LLMNotConfigured):
        llm.get_provider(st)
    st.llm_provider = "anthropic"
    with pytest.raises(llm.LLMNotConfigured):
        llm.get_provider(st)
    st.llm_provider = "fake"
    assert isinstance(llm.get_provider(st), llm.FakeProvider)


HISTORY = [
    {"role": "user", "text": "start Gibbs?"},
    {"role": "assistant", "text": "", "tool_calls": [ToolCall("get_player", {"name": "x"},
                                                              "t1")]},
    {"role": "tool", "results": [(ToolCall("get_player", {"name": "x"}, "t1"), {"ok": 1}),
                                 (ToolCall("get_player", {"name": "y"}, "t2"),
                                  {"error": "no player"})]},
]


def test_gemini_history_conversion():
    contents = llm.GeminiProvider.contents(HISTORY)
    assert [c.role for c in contents] == ["user", "model", "user"]
    responses = [p.function_response for p in contents[2].parts]
    assert [r.name for r in responses] == ["get_player", "get_player"]
    assert responses[0].response == {"ok": 1}


def test_anthropic_history_conversion():
    msgs = llm.AnthropicProvider.messages(HISTORY)
    assert [m["role"] for m in msgs] == ["user", "assistant", "user"]
    results = msgs[2]["content"]
    assert [r["tool_use_id"] for r in results] == ["t1", "t2"]
    assert [r["is_error"] for r in results] == [False, True]


def test_gemini_rate_limit_becomes_busy():
    from google.genai import errors

    def raise_429(**kw):
        raise errors.APIError(429, {"error": {"message": "quota", "status": "EXHAUSTED"}})

    p = llm.GeminiProvider("test-key")
    p.client = SimpleNamespace(models=SimpleNamespace(generate_content=raise_429))
    with pytest.raises(llm.LLMBusy):
        p.generate("sys", [{"role": "user", "text": "hi"}], chat.TOOLS)


def gemini_with(busy: set[str]):
    """A GeminiProvider whose client answers 'from <model>' unless the model is busy (503).
    Records which models were tried."""
    from google.genai import errors, types

    tried = []

    def generate_content(model, contents, config):
        tried.append(model)
        if model in busy:
            raise errors.APIError(503, {"error": {"message": "high demand",
                                                  "status": "UNAVAILABLE"}})
        part = types.Part(text=f"from {model}")
        return SimpleNamespace(candidates=[SimpleNamespace(
            content=types.Content(role="model", parts=[part]))])

    p = llm.GeminiProvider("test-key", "main", ["lite", "main", ""])
    p.client = SimpleNamespace(models=SimpleNamespace(generate_content=generate_content))
    return p, tried


def test_gemini_falls_back_to_the_next_model_when_busy():
    p, tried = gemini_with(busy={"main"})
    assert p.fallbacks == ["lite"]  # duplicates of the main model and blanks dropped
    turn = p.generate("sys", [{"role": "user", "text": "hi"}], chat.TOOLS)
    assert tried == ["main", "lite"]
    assert (turn.text, turn.model) == ("from lite", "lite")

    p, tried = gemini_with(busy={"main", "lite"})
    with pytest.raises(llm.LLMBusy):
        p.generate("sys", [{"role": "user", "text": "hi"}], chat.TOOLS)
    assert tried == ["main", "lite"]


def test_gemini_follow_up_stays_on_the_model_that_made_the_tool_call():
    from google.genai import types

    raw = types.Content(role="model", parts=[types.Part(text="calling a tool")])
    history = [{"role": "user", "text": "hi"},
               {"role": "assistant", "text": "", "tool_calls": [], "raw": raw,
                "provider": "gemini", "model": "lite"},
               {"role": "tool", "results": []}]
    p, tried = gemini_with(busy=set())
    assert p.generate("sys", history, chat.TOOLS).model == "lite"
    assert tried == ["lite"]  # main isn't free to take over mid-question

    p, tried = gemini_with(busy={"lite"})
    with pytest.raises(llm.LLMBusy):
        p.generate("sys", history, chat.TOOLS)
    assert tried == ["lite"]


def test_answer_reports_the_model_that_actually_answered(tools):
    class Lite:
        name, model = "gemini", "main"

        def generate(self, system, history, tools, allow_tools=True):
            if allow_tools:
                return Turn(text="", tool_calls=[ToolCall("get_playoff_odds", {}, "1")],
                            model="lite")
            assert history[-2]["model"] == "lite"  # the tool-call turn records its model
            return Turn(text="done", model="lite")

    r = chat.answer(Lite(), tools, "my odds?")
    assert (r["reply"], r["model"]) == ("done", "lite")


# ----------------------------------------------------------------- endpoint
@pytest.fixture
def chat_client(monkeypatch, fast_sims):
    monkeypatch.setattr(get_settings(), "llm_provider", "fake")
    app.dependency_overrides[get_service] = AdvisorFakeService
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_chat_endpoint(chat_client):
    r = chat_client.post("/advisor/chat", json={"team_id": "T0",
                                                "message": "any waiver pickups?"})
    assert r.status_code == 200
    body = r.json()
    assert body["provider"] == "fake" and body["reply"].startswith("[fake advisor] Add")
    assert body["tools_used"][0]["args"] == {"section": "waivers"}


def test_chat_endpoint_errors(chat_client, monkeypatch):
    assert chat_client.post("/advisor/chat", json={"team_id": "T0", "message": ""}
                            ).status_code == 422
    assert chat_client.post("/advisor/chat", json={"team_id": "T9", "message": "hi"}
                            ).status_code == 404

    class Busy:
        name, model = "busy", "busy"

        def generate(self, *a, **k):
            raise llm.LLMBusy(llm.BUSY_MESSAGE)

    monkeypatch.setattr(Service, "chat_provider", lambda self: Busy())
    r = chat_client.post("/advisor/chat", json={"team_id": "T0", "message": "trades?"})
    assert r.status_code == 429 and r.json()["detail"] == "Advisor is busy, try again in a minute."
    assert r.headers["Retry-After"] == "60"

    class Broken(Busy):
        def generate(self, *a, **k):
            raise llm.LLMError("bad response")

    monkeypatch.setattr(Service, "chat_provider", lambda self: Broken())
    r = chat_client.post("/advisor/chat", json={"team_id": "T0", "message": "trades?"})
    assert r.status_code == 502 and "bad response" in r.json()["detail"]


def test_chat_without_a_key_is_503_but_the_report_still_works(monkeypatch, fast_sims):
    monkeypatch.setattr(get_settings(), "llm_provider", "gemini")
    monkeypatch.setattr(get_settings(), "gemini_api_key", "")
    app.dependency_overrides[get_service] = AdvisorFakeService
    try:
        c = TestClient(app)
        r = c.post("/advisor/chat", json={"team_id": "T0", "message": "hi"})
        assert r.status_code == 503 and "GEMINI_API_KEY" in r.json()["detail"]
        assert c.get("/advisor/T0").status_code == 200
    finally:
        app.dependency_overrides.clear()
