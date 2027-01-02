"""`meta.human_decisions` in the stats model: open plus answered of the last 90 days.

Search: meta human_decisions tests, human decisions in stats model tests
"""
from clacoto.human_.human_store import human_store_add
from clacoto.tool_.tool_stats import TOOL_STATS_MODEL_VERSION, tool_stats_model


def test_model_carries_human_decisions_and_bumped_version(tmp_path, monkeypatch):
    """Model 70 carries `meta.human_decisions` from the human store path."""
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    target = str(tmp_path / 'human_decisions.json')
    human_store_add('Deploy?', 'A person must choose', 'Ask first', now=1000.0, target=target)
    proj = tmp_path / 'proj'
    proj.mkdir()
    model = tool_stats_model(days=7, root=str(proj), catalog=[], now=2000.0,
                             usage_path=str(tmp_path / 'u.jsonl'),
                             recipes_path=str(tmp_path / 'r.jsonl'),
                             missing_path=str(tmp_path / 'm.jsonl'),
                             journal_path=str(tmp_path / 'j.jsonl'),
                             tokens_cache_path=str(tmp_path / 't.json'),
                             human_decisions_path=target)
    assert model['version'] == TOOL_STATS_MODEL_VERSION == 70
    rows = model['meta']['human_decisions']
    assert len(rows) == 1 and rows[0]['what'] == 'Deploy?' and rows[0]['status'] == 'open'
