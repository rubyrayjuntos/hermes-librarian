"""PR 4b (CAP-025): differential property tests, core vs legacy ingest.

Pure helpers extracted to castellan._ingest_docs / _age_cypher must match
legacy hermes_librarian.ingest / age_cypher exactly, including chunk_text
no-character-loss. 200 examples each.
"""
from __future__ import annotations

from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st

from castellan import _age_cypher as core_cy
from castellan import _ingest_docs as core
from hermes_librarian import age_cypher as legacy_cy
from hermes_librarian import ingest as legacy

SETTINGS = settings(max_examples=200, deadline=None)
TEXT = st.text(alphabet=st.characters(exclude_categories=("Cs",)), max_size=300)


@SETTINGS
@given(TEXT, st.integers(min_value=1, max_value=120))
def test_chunk_text_identical_and_lossless(text, max_chars):
    got = core.chunk_text(text, max_chars)
    assert got == legacy.chunk_text(text, max_chars)
    assert "".join(got) == text
    assert all(len(c) <= max_chars for c in got)


@SETTINGS
@given(
    st.lists(
        st.text(alphabet="abcXYZ019._/-", min_size=1, max_size=24),
        max_size=8,
    ),
    st.sampled_from(["Python", "TypeScript", "JavaScriptReact", "Documentation", "SQL"]),
)
def test_module_and_dependency_extraction_identical(parts, lang):
    rel = "/".join(parts) + "/mod.py"
    assert core.module_for(rel) == legacy.module_for(rel)
    content = "\n".join(
        [
            "import os.path",
            "from .rel import thing",
            "from pkg.sub import x",
            "import {a} from './local'",
            "const r = require('fs')",
            "[doc](guide.md) [code](src/app.py)",
            *parts,
        ]
    )
    assert core.extract_dependencies(content, lang) == legacy.extract_dependencies(
        content, lang
    )
    for dep in core.extract_dependencies(content, lang):
        assert core.dep_kind(dep) == legacy.dep_kind(dep)


@SETTINGS
@given(
    st.dictionaries(
        st.text(alphabet="abcXYZ019._/-", min_size=1, max_size=20),
        st.text(alphabet="0123456789abcdef", min_size=8, max_size=16),
        max_size=6,
    ),
    st.dictionaries(
        st.text(alphabet="abcXYZ019._/-", min_size=1, max_size=20),
        st.text(alphabet="0123456789abcdef", min_size=8, max_size=16),
        max_size=6,
    ),
)
def test_diff_state_identical(tmp_path_factory, prev, current_files):
    # Materialize one tree; prev is arbitrary prior state. Both diffs walk
    # the same tree, so changed/skipped/deleted/current must agree exactly.
    root = tmp_path_factory.mktemp("tree")
    for rel, digest in current_files.items():
        if ".." in rel or rel.startswith("/"):
            continue
        p = root / (rel + ".py")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(digest, encoding="utf-8")
    got = core.diff_state(root, prev)
    want = legacy.diff_state(root, prev)
    assert got.current == want.current
    assert got.skipped == want.skipped
    assert got.deleted == want.deleted
    assert [(str(a), b, c, d) for a, b, c, d in got.changed] == [
        (str(a), b, c, d) for a, b, c, d in want.changed
    ]
    for rel in got.current:
        assert core.file_hash(root / rel) == legacy.file_hash(root / rel)


@SETTINGS
@given(TEXT, st.dictionaries(st.text(alphabet="abcXYZ019_", min_size=1, max_size=8),
                              st.one_of(st.text(max_size=20), st.integers(),
                                        st.floats(allow_nan=False), st.booleans(),
                                        st.none()),
                              max_size=5))
def test_age_cypher_identical(text, props):
    assert core_cy.age_str(text) == legacy_cy.age_str(text)
    assert core_cy.age_props(props) == legacy_cy.age_props(props)
    assert core_cy.cypher_dollar_quote(text) == legacy_cy.cypher_dollar_quote(text)
    body, params = core_cy.vertex_merge_body("File", "path", text, props, mode="plus")
    want_body, want_params = legacy_cy.vertex_merge_body(
        "File", "path", text, props, mode="plus")
    assert (body, params) == (want_body, want_params)
    assert core_cy.cypher_statement("g", body, "id agtype", params) == \
        legacy_cy.cypher_statement("g", want_body, "id agtype", want_params)
    assert core_cy.savepoint_name("ing_v", 3) == legacy_cy.savepoint_name("ing_v", 3)


def test_constants_identical():
    assert core.MAX_CHUNK_CHARS == legacy.MAX_CHUNK_CHARS == 4000
    assert core.MAX_FILE_BYTES == legacy.MAX_FILE_BYTES
    assert core.IGNORED_DIRS == legacy.IGNORED_DIRS
    assert core.BINARY_EXTENSIONS == legacy.BINARY_EXTENSIONS
    assert core.EXTENSIONS == legacy.EXTENSIONS
    assert core.DEFAULT_OWNER == legacy.AGENT_IDENTITY == "librarian"
    assert Path(core.default_state_file(Path("/tmp/x"), Path("/tmp/base"))).name == \
        Path(legacy.default_state_file(Path("/tmp/x"))).name
