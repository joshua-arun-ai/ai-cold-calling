from collections import Counter

import pytest

from engine.scoring import COLUMNS, add_row, decide, load_rows, main, summarise, validate_row
from engine.testplan import build_plan, ready_scripts

HEADER = ",".join(COLUMNS) + "\n"


def row(stack="pipecat", score=4, **kw):
    base = {"date": "2027-01-02", "stack": stack, "llm": "claude", "script": "restaurant_cafe",
            "tester": "alex", "latency": score, "voice": score, "interruptions": score,
            "on_script": score, "notes": ""}
    base.update(kw)
    return base


def write(tmp_path, rows):
    f = tmp_path / "scores.csv"
    f.write_text(HEADER)
    for r in rows:
        add_row(str(f), r)
    return str(f)


def test_validate_rejects_score_out_of_range():
    with pytest.raises(ValueError, match="1 to 5"):
        validate_row(row(latency=6))


def test_validate_rejects_unknown_stack_and_script():
    with pytest.raises(ValueError, match="stack"):
        validate_row(row(stack="vocode"))
    with pytest.raises(ValueError, match="script"):
        validate_row(row(script="estate_agents"))


def test_validate_rejects_bad_date_and_blank_field():
    with pytest.raises(ValueError, match="date"):
        validate_row(row(date="2 Jan"))
    with pytest.raises(ValueError, match="tester"):
        validate_row(row(tester=" "))


def test_add_row_creates_file_with_header(tmp_path):
    f = tmp_path / "new.csv"
    add_row(str(f), row(stack="Vapi"))
    assert f.read_text().splitlines()[0] == ",".join(COLUMNS)
    assert load_rows(str(f))[0]["stack"] == "vapi"


def test_bad_row_in_file_names_the_line(tmp_path):
    f = tmp_path / "s.csv"
    f.write_text(HEADER + "2027-01-02,pipecat,claude,restaurant_cafe,a,4,4,9,4,\n")
    with pytest.raises(ValueError, match="line 2"):
        summarise(str(f))


def test_missing_file_means_no_calls(tmp_path):
    assert summarise(str(tmp_path / "none.csv")) == []


def test_decide_waits_for_enough_calls(tmp_path):
    path = write(tmp_path, [row("pipecat")] * 5 + [row("livekit")] * 2)
    result = decide(path)
    assert result["pick"] is None
    assert "livekit" in result["reason"] and "vapi" in result["reason"]
    assert "8 more calls" in result["reason"]


def test_decide_clear_winner(tmp_path):
    path = write(tmp_path, [row("pipecat", 3)] * 5 + [row("livekit", 3)] * 5 + [row("vapi", 5)] * 5)
    result = decide(path)
    assert result["pick"] == "vapi"
    assert "clear lead" in result["reason"]


def test_decide_close_scores_go_to_cheapest(tmp_path):
    # Vapi edges it on score but not by a clear lead, so cost decides.
    rows = ([row("pipecat", 4)] * 5 + [row("livekit", 4)] * 5
            + [row("vapi", 4)] * 4 + [row("vapi", 5)])
    result = decide(write(tmp_path, rows))
    costs = {e["stack"]: e["usd_per_min"] for e in result["table"]}
    assert result["pick"] == min(costs, key=costs.get)
    assert result["pick"] != "vapi"


def test_cli_add_then_decide(tmp_path, capsys):
    f = str(tmp_path / "s.csv")
    assert main(["--file", f, "add", "--stack", "pipecat", "--llm", "claude",
                 "--script", "restaurant_cafe", "--tester", "sam", "--latency", "4",
                 "--voice", "3", "--interruptions", "5", "--on-script", "4"]) == 0
    assert main(["--file", f, "decide"]) == 0
    out = capsys.readouterr().out
    assert "Logged pipecat call by sam" in out
    assert "Not enough calls yet" in out


def test_cli_bad_score_returns_error(tmp_path, capsys):
    code = main(["--file", str(tmp_path / "s.csv"), "add", "--stack", "pipecat", "--llm", "c",
                 "--script", "restaurant_cafe", "--tester", "a", "--latency", "0",
                 "--voice", "3", "--interruptions", "3", "--on-script", "3"])
    assert code == 1
    assert "latency must be 1 to 5" in capsys.readouterr().err


def test_old_csv_argument_still_works(tmp_path, capsys):
    path = write(tmp_path, [row("pipecat")])
    assert main([path]) == 0
    assert "pipecat" in capsys.readouterr().out


def test_unwritten_script_left_out_of_plan(tmp_path, monkeypatch):
    import shutil
    import engine.testplan
    for name in ("restaurant_cafe", "music_school"):
        shutil.copy(engine.testplan.SCRIPTS_DIR / f"{name}.yaml", tmp_path)
    (tmp_path / "draft.yaml").write_text("caller_name: Sam\ncompany: Example\ngoal: TODO\nopening: Hi\n")
    monkeypatch.setattr(engine.testplan, "SCRIPTS_DIR", tmp_path)
    assert ready_scripts() == ["music_school", "restaurant_cafe"]


def test_plan_spreads_calls_evenly():
    plan = build_plan(20, scripts=["restaurant_cafe", "music_school"], testers=["alex", "sam"])
    assert len(plan) == 20
    stacks = Counter(p["stack"] for p in plan)
    assert max(stacks.values()) - min(stacks.values()) <= 1
    scripts = Counter(p["script"] for p in plan)
    assert max(scripts.values()) - min(scripts.values()) <= 3
    for p in plan:
        assert p["tester"] in ("alex", "sam")
    # No stack twice in a row.
    assert all(a["stack"] != b["stack"] for a, b in zip(plan, plan[1:]))


def test_plan_rotates_who_goes_first():
    plan = build_plan(9, testers=["alex"])
    firsts = [plan[i]["stack"] for i in (0, 3, 6)]
    assert len(set(firsts)) == 3


def test_plan_needs_a_script():
    with pytest.raises(ValueError):
        build_plan(20, scripts=[])
