from bot.analysis.ai import _anchor_to_market


def test_disagreement_blends_toward_market():
    r = {"probabilities": {"p1": 30, "x": 10, "p2": 60}, "market": {"p1": 60, "x": 15, "p2": 25}}
    _anchor_to_market(r)
    assert r["probabilities"]["p1"] > r["probabilities"]["p2"]
    assert r["ai_probabilities"]["p2"] == 60


def test_agreement_untouched_and_close_match_skipped():
    r = {"probabilities": {"p1": 40, "x": 30, "p2": 30}, "market": {"p1": 38, "x": 30, "p2": 32}}
    _anchor_to_market(r)
    assert r["probabilities"] == {"p1": 40, "x": 30, "p2": 30}
    assert r["skip"] and "Равный матч" in r["skip_reason"]


def test_two_way_never_close_skip():
    r = {"probabilities": {"p1": 52, "x": 0, "p2": 48}, "market": {"p1": 51, "x": 0, "p2": 49}}
    _anchor_to_market(r)
    assert not r.get("skip")
