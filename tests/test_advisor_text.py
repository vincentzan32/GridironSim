"""The advisor's words: trade messages, the report given to the LLM, and LLM error handling."""

from types import SimpleNamespace as NS

import httpx
import pytest

from ffproj.advisor import chat, llm, messages, trades
from ffproj.advisor.llm import ToolCall
from ffproj.advisor.sim import Evaluator
from tests import test_advisor
from tests.test_advisor import make_ctx
from tests.test_api import AdvisorFakeService


def _side(points=0.0, playoff=(None, None), title=(None, None)):
    return {"sim_points_delta": points, "playoff_prob_before": playoff[0],
            "playoff_prob_after": playoff[1], "champion_prob_before": title[0],
            "champion_prob_after": title[1]}


@pytest.mark.parametrize("side,want", [
    (_side(6.0), "adds about 2.0 points a week"),
    (_side(0.3), "about even for your lineup"),
    (_side(-6.0), "costs your lineup about 2.0 points a week"),
    (_side(6.0, playoff=(0.40, 0.55)), "playoff odds from 40% to 55%"),
    (_side(6.0, playoff=(1.0, 1.0), title=(0.080, 0.088)), "title odds from 8% to 9%"),
])
def test_the_pitch_says_what_they_gain(side, want):
    assert want in messages._pitch(NS(weeks=[3, 4, 5]), side)


def _card(name, pos="WR"):
    return {"name": name, "position": pos, "team": "DET"}


def test_a_two_for_one_names_the_drop():
    trade = {"partner": {"owner": "Sam"}, "give": [_card("A"), _card("B"), _card("C", "RB")],
             "get": [_card("D")], "partner_drops": [_card("E")], "them": _side(3.0)}
    text = messages.two_team(NS(weeks=[3]), trade)
    assert "I send you A (WR), B (WR) and C (RB) for D (WR)" in text
    assert "dropping E (WR)" in text


def test_a_three_way_message_spells_out_every_move():
    me, b, c = ({"team_id": t, "owner": o} for t, o in (("T0", "Me"), ("T1", "Bo"), ("T2", "Cy")))
    trade = {"teams": [b, c], "others": {"T1": _side(3.0), "T2": _side(0.0)}, "moves": [
        {"player": _card("A"), "from": me, "to": b}, {"player": _card("B"), "from": b, "to": c},
        {"player": _card("C"), "from": c, "to": me}]}
    text = messages.three_way(NS(weeks=[3]), trade)
    assert text.startswith("Hey Bo and Cy!")
    assert "Me sends A (WR) to Bo; Bo sends B (WR) to Cy; Cy sends C (WR) to Me" in text
    assert "Cy: by my projections it's about even" in text


# ----------------------------------------------------------------- trades
def test_trades_without_a_bracket_are_judged_on_points_and_playoff_odds():
    r = {"champion_prob_delta": None, "playoff_prob_delta": 0.01, "sim_points_delta": 2.0}
    assert trades._good_for_me(r)
    assert not trades._good_for_me({**r, "sim_points_delta": -1.0})
    assert not trades._good_for_me({**r, "playoff_prob_delta": -0.1})


def _cycle(their_rb, their_te):
    """T0 is deep at RB and thin at WR, T1 deep at TE, T2 deep at WR. How much T1 and T2 gain
    depends on how good their own RB and TE already are."""
    return {
        "T0": [("a_qb", "QB", 18), ("a_rb1", "RB", 16), ("a_rb2", "RB", 15), ("a_rb3", "RB", 14),
               ("a_rb4", "RB", 13), ("a_wr1", "WR", 5), ("a_wr2", "WR", 4), ("a_te", "TE", 9)],
        "T1": [("b_qb", "QB", 17), ("b_rb1", "RB", their_rb), ("b_rb2", "RB", their_rb),
               ("b_wr1", "WR", 12), ("b_wr2", "WR", 11), ("b_te1", "TE", 14), ("b_te2", "TE", 13),
               ("b_te3", "TE", 13)],
        "T2": [("c_qb", "QB", 16), ("c_rb1", "RB", 12), ("c_rb2", "RB", 11), ("c_wr1", "WR", 15),
               ("c_wr2", "WR", 14), ("c_wr3", "WR", 13), ("c_wr4", "WR", 13),
               ("c_te", "TE", their_te)],
        "T3": test_advisor.ROSTERS["T3"],
    }


def test_three_way_trades_that_help_rivals_more_are_dropped(monkeypatch):
    monkeypatch.setattr(test_advisor, "ROSTERS", _cycle(their_rb=5, their_te=3))
    ctx = make_ctx(statuses={}, n_sims=2000)
    ev = Evaluator(ctx.league, ctx.book, 2000, seed=1)
    assert trades.screen_three_way(ctx, trades.Values(ctx, ev))  # every lineup improves...
    assert trades.three_way(ctx, ev) == []                       # ...but my title odds fall


def test_three_way_ideas_give_and_get_one_player_each(monkeypatch):
    monkeypatch.setattr(test_advisor, "ROSTERS", _cycle(their_rb=12, their_te=12))
    ctx = make_ctx(statuses={}, n_sims=2000)
    ideas = trades.three_way(ctx, Evaluator(ctx.league, ctx.book, 2000, seed=1))
    assert ideas
    for t in ideas:
        senders = [m["from"]["team_id"] for m in t["moves"]]
        assert senders[0] == "T0" and len(set(senders)) == 3
        assert [m["to"]["team_id"] for m in t["moves"]] == senders[1:] + senders[:1]
        assert t["message"].startswith("Hey ")
    shown = chat.compact_report(_report(three_way=ideas), "trades")["trades"]["three_way"]
    assert "sends" in shown[0]["summary"] and shown[0]["drafted_message"]


def _report(**trade_ideas):
    return {"team": {"name": "Mine"}, "week": 3, "weeks": [3, 4],
            "odds": {"playoff_prob": 0.5, "champion_prob": None},
            "trades": {"open": True, "deadline": None, "two_team": [], "three_way": [],
                       **trade_ideas}}


def test_two_team_ideas_mention_who_they_would_drop():
    impact = _side(3.0, title=(0.1, 0.2))
    idea = {"partner": {"name": "Bo's team", "owner": "Bo"}, "give": [_card("A")],
            "get": [{**_card("B"), "injury_status": "Out"}], "partner_drops": [_card("C")],
            "me": impact, "them": _side(1.0), "win_win": True, "message": "Hey"}
    shown = chat.compact_report(_report(two_team=[idea]), "trades")["trades"]["two_team"][0]
    assert shown["they_drop"] == "C (WR, DET)"
    assert "B (WR, DET) [Out]" in shown["summary"] and shown["their_title_odds"] is None
    assert "drafted_message" not in chat.compact_report(
        _report(two_team=[idea]), "trades", messages=False)["trades"]["two_team"][0]


def test_room_for_a_pickup():
    p = _card("A")
    assert chat._room({"drop": p}).startswith("drop A")
    assert chat._room({"move_to_ir": p}) == "move A (WR, DET) to IR"
    assert chat._room({}) == "use an open bench spot"
    assert chat.who(None) is None


# ----------------------------------------------------------------- chat tools
def test_tools_explain_bad_requests():
    tools = chat.AdvisorTools(AdvisorFakeService(), "T0")
    assert "section must be" in tools.run("get_recommendations", {"section": "x"})["error"]
    assert "no projections for week 17" in tools.run(
        "compare_players", {"player_a": "a_qb", "player_b": "b_qb", "week": 17})["error"]
    assert "at least one player" in tools.run("evaluate_trade", {"give": [], "get": []})["error"]


def test_trade_tool_reports_roster_moves_and_a_passed_deadline():
    svc = AdvisorFakeService()
    svc.lg.trade_deadline, svc.lg.current_week = 2, 3
    r = chat.AdvisorTools(svc, "T0").run(
        "evaluate_trade", {"give": ["a_rb3"], "get": ["b_wr3", "b_rb3"]})
    assert r["you"]["team"] == "Team T0" and "Team T0" in r["roster_moves_needed"]
    assert "deadline (week 2) has passed" in r["note"]


# ----------------------------------------------------------------- LLM providers
def _claude(result):
    def create(**kw):
        if isinstance(result, Exception):
            raise result
        return result

    p = llm.AnthropicProvider("test-key")
    p.client = NS(beta=NS(messages=NS(create=create)))
    return p


ASK = ("system", [{"role": "user", "text": "hi"}], chat.TOOLS)


def test_claude_replies_become_turns():
    turn = _claude(NS(stop_reason="tool_use", content=[
        NS(type="text", text=" Looking. "),
        NS(type="tool_use", name="get_player", input={"name": "x"}, id="t1")])).generate(*ASK)
    assert turn.text == "Looking." and turn.tool_calls == [
        ToolCall("get_player", {"name": "x"}, "t1")]
    refused = _claude(NS(stop_reason="refusal", content=[])).generate(*ASK)
    assert "can't help" in refused.text


def test_claude_history_keeps_its_own_turns_unchanged():
    raw = [{"type": "text", "text": "kept"}]
    out = llm.AnthropicProvider.messages(
        [{"role": "assistant", "text": "x", "raw": raw, "provider": "anthropic"}])
    assert out[0]["content"] is raw


def _status(cls, code):
    req = httpx.Request("POST", "https://example.invalid")
    return cls("no", response=httpx.Response(code, request=req), body=None)


def test_claude_errors_are_sorted_into_busy_and_broken():
    import anthropic
    busy = [_status(anthropic.RateLimitError, 429), _status(anthropic.InternalServerError, 529)]
    broken = [_status(anthropic.AuthenticationError, 401), _status(anthropic.BadRequestError, 400),
              anthropic.APIConnectionError(request=httpx.Request("POST", "https://x.invalid"))]
    for e in busy:
        with pytest.raises(llm.LLMBusy):
            _claude(e).generate(*ASK)
    for e in broken:
        with pytest.raises(llm.LLMError):
            _claude(e).generate(*ASK)


def test_gemini_errors_and_empty_answers():
    from google.genai import errors, types

    def provider(result):
        def generate_content(**kw):
            if isinstance(result, Exception):
                raise result
            return result
        p = llm.GeminiProvider("test-key")
        p.client = NS(models=NS(generate_content=generate_content))
        return p

    for e in (errors.APIError(400, {"error": {"message": "bad", "status": "X"}}), OSError("net")):
        with pytest.raises(llm.LLMError):
            provider(e).generate(*ASK)
    assert provider(NS(candidates=[])).generate(*ASK).text == ""
    call = types.Part(function_call=types.FunctionCall(name="get_player", args={"name": "x"}))
    content = types.Content(role="model", parts=[call])
    turn = provider(NS(candidates=[NS(content=content)])).generate(*ASK)
    assert turn.tool_calls[0].name == "get_player"


def test_providers_come_from_the_settings():
    st = NS(llm_provider="gemini", gemini_api_key="k", gemini_model="",
            gemini_fallback_models="a, b", anthropic_api_key="k", anthropic_model="")
    assert llm.get_provider(st).fallbacks == ["a", "b"]
    st.llm_provider = "anthropic"
    assert llm.get_provider(st).model == llm.ANTHROPIC_DEFAULT_MODEL
    st.llm_provider = "other"
    with pytest.raises(llm.LLMNotConfigured):
        llm.get_provider(st)


@pytest.mark.parametrize("tool,result,want", [
    ("x", {"error": "no"}, "Error: no"),
    ("get_playoff_odds", {"teams": []}, "No odds."),
    ("x", {"start_sit": {"swaps": []}}, "already the best one"),
    ("x", {"waivers": []}, "No waiver adds"),
    ("x", {"waivers": [{"add": "A", "room": "drop B", "title_odds": "1%"}]}, "Add A, drop B"),
    ("x", {"ir": {"stashes": []}}, "No IR stash"),
    ("x", {"ir": {"stashes": [{"player": "A", "if_he_returns": "up"}]}}, "Stash A (up)"),
    ("x", {"trades": {"two_team": []}}, "No trade ideas"),
    ("x", {}, "Done."),
])
def test_fake_provider_summaries(tool, result, want):
    assert want in llm.fake_summary(tool, result)
