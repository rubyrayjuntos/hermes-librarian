"""Backfill links ABOUT edges via AboutConceptLinker composition."""
from hermes_librarian.about_concepts import AboutConceptLinker
from hermes_librarian.backfill import _make_about_linker
from castellan_hermes.provider import HermesLibrarianMemoryProvider


def test_provider_mro_still_excludes_linker():
    assert AboutConceptLinker not in HermesLibrarianMemoryProvider.__mro__
    assert not hasattr(HermesLibrarianMemoryProvider, "_link_turn_concepts")


def test_backfill_linker_is_composed_not_provider():
    linker = _make_about_linker()
    assert type(linker) is AboutConceptLinker
    assert linker._concept_names is None
    assert linker._concept_emb == {}
    assert hasattr(linker, "_link_turn_concepts")
