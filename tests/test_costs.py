import pytest

from engine.costs import (
    LLM_PRICES,
    STACK_OPTIONS,
    TELEPHONY,
    campaign_cost,
    compare,
    cost_breakdown,
    llm_cost_per_minute,
    main,
)


def test_every_stack_uses_known_telephony():
    assert all(s.telephony in TELEPHONY for s in STACK_OPTIONS.values())


def test_mobile_costs_more_than_landline():
    for t in TELEPHONY.values():
        assert t.per_minute("mobile") > t.per_minute("landline")


def test_bad_destination_rejected():
    with pytest.raises(ValueError):
        TELEPHONY["twilio_voice"].per_minute("satellite")


def test_llm_cost_haiku_4_5():
    # 4 turns x (2500 x $1/M + 60 x $5/M) = 4 x 0.0028 = 0.0112
    assert llm_cost_per_minute("claude_haiku_4_5") == pytest.approx(0.0112)


def test_unknown_llm_and_stack():
    with pytest.raises(KeyError):
        llm_cost_per_minute("gpt-9")
    with pytest.raises(KeyError):
        cost_breakdown("bland")


def test_breakdown_adds_up():
    b = cost_breakdown("vapi")
    assert b["total"] == pytest.approx(b["platform"] + b["phone"] + b["speech"] + b["llm"], abs=1e-4)
    assert b["platform"] == 0.05


def test_self_hosted_is_cheapest_and_vapi_dearest():
    rows = compare()
    assert rows[0]["key"] in ("pipecat_self", "livekit_self")
    assert rows[-1]["key"] == "vapi"
    assert len(rows) == len(STACK_OPTIONS)


def test_cheaper_llm_lowers_total():
    assert cost_breakdown("pipecat_self", llm_key="gpt_4_1_nano")["total"] < cost_breakdown("pipecat_self")["total"]
    assert set(LLM_PRICES) >= {"claude_haiku_4_5", "gemini_3_flash"}


def test_campaign_cost():
    per_min = cost_breakdown("livekit_cloud")["total"]
    assert campaign_cost("livekit_cloud", 200, 2) == pytest.approx(per_min * 400, abs=0.01)
    assert campaign_cost("vapi", 0, 2) == 0
    with pytest.raises(ValueError):
        campaign_cost("vapi", -1, 2)


def test_cli_prints_table(capsys):
    main(["--to", "landline", "--calls", "20"])
    out = capsys.readouterr().out
    assert "vapi" in out and "20 calls" in out
