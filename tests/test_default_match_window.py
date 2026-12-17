"""span_window defaults to "match" (Decision 30 free half; the judged half is not run yet).

Only span_window changes: the other Sprint 9 flags keep their off defaults, and
span_window: head in config restores the old first-600-chars rendering.
"""
from test_sprint9_packer_flower import _items, _s9_yaml

from hermes_librarian.config import HermesLibrarianConfig


def test_span_window_defaults_to_match_and_other_sprint9_flags_stay_off():
    c = HermesLibrarianConfig()
    assert c.span_window == "match"
    assert (c.neighbor_radius, c.neighbor_source, c.pointer_promote) == (1, "sql", False)


def test_yaml_head_opts_back_out(tmp_path, monkeypatch):
    cfg = _s9_yaml(tmp_path, monkeypatch, "  span_window: head\n")
    assert cfg.span_window == "head"


def test_yaml_without_span_window_gets_match(tmp_path, monkeypatch):
    cfg = _s9_yaml(tmp_path, monkeypatch, "  full_span_cap: 4\n")
    assert cfg.span_window == "match"


def test_default_config_renders_the_matched_window_through_the_provider_rule():
    from castellan_hermes.provider_helpers import format_span_injection

    c = HermesLibrarianConfig()
    query = "Lisbon tram Alfama"
    block = format_span_injection(_items(), token_budget=1080,
                                  match_query=(query if c.span_window == "match" else None))
    assert "Lisbon tram 28" in block
