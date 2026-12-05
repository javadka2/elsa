"""Offline benchmark metric contracts; no model, network or real index used."""
import json
import tempfile
from pathlib import Path
from search.bench import aggregate, load_cases, score_case

with tempfile.TemporaryDirectory() as temp:
    root = Path(temp)
    a, b, c = (str(root / name) for name in ("a.md", "b.md", "c.md"))
    case = {"query": "test", "relevant_paths": ["a.md", "b.md"]}
    scored = score_case(case, [c, a, a, b], root, {a, b, c})
    assert scored["covered"] and scored["hit@1"] == 0 and scored["hit@5"] == 1
    assert scored["mrr"] == 0.5 and scored["precision@5"] == 0.4 and scored["recall@10"] == 1
    assert 0 < scored["ndcg@10"] < 1
    absent = score_case(case, [a], root, {a})
    assert not absent["covered"]
    assert aggregate([scored, absent])["recall@10"] == 1
    assert aggregate([absent])["mrr"] is None
    legacy = score_case({"query": "test", "expect": ["a.md"]}, [a], root, {a})
    assert legacy["hit@1"] == 1 and "precision@5" not in legacy
    p = root / "cases.json"
    p.write_text(json.dumps([case]))
    assert load_cases(p) == [case]
    p.write_text(json.dumps([{"query": "test", "relevant_paths": ["../outside"]}]))
    try:
        load_cases(p)
    except ValueError:
        pass
    else:
        raise AssertionError("Escaping root must be rejected")

print("Deep Search benchmark metric tests passed.")
