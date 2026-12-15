"""Tests for scripts/launch/launch_post.py (launch posting workflow).

All HTTP is mocked: no test touches the network.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "launch"))

import launch_post as lp  # noqa: E402


def write_post(d: Path, name: str, fm: dict, body: str) -> Path:
    lines = ["---"]
    for k, v in fm.items():
        if isinstance(v, bool):
            v = "true" if v else "false"
        if isinstance(v, str) and (":" in v or v.startswith(("[", "{", "'", '"'))):
            v = json.dumps(v)
        lines.append(f"{k}: {v}")
    lines.append("---")
    p = d / name
    p.write_text("\n".join(lines) + "\n" + body, encoding="utf-8")
    return p


def base_fm(channel: str, wave: int = 1, enabled: bool = True, **extra) -> dict:
    fm = {
        "channel": channel,
        "wave": wave,
        "scheduled_utc": "2026-12-17T14:00:00Z",
        "enabled": enabled,
    }
    fm.update(extra)
    return fm


class FakeHTTP:
    """Records requests; returns canned responses keyed by (method, url substring)."""

    def __init__(self, routes=None):
        self.routes = routes or []
        self.calls = []

    def __call__(self, method, url, headers=None, body=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body)
        self.calls.append({"method": method, "url": url, "headers": dict(headers or {}), "body": body})
        for m, sub, status, resp in self.routes:
            if m == method and sub in url:
                if callable(resp):
                    resp = resp(body)
                return lp.Response(status, resp)
        return lp.Response(404, {"message": "no route"})

    def writes(self):
        return [c for c in self.calls if c["method"] in ("POST", "PUT", "PATCH", "DELETE")]


VARS = {"REPO_URL": "https://github.com/rubyrayjuntos/hermes-librarian"}


# ---------------------------------------------------------------- parsing


def test_parse_front_matter_and_thread(tmp_path):
    p = write_post(
        tmp_path,
        "bluesky.md",
        base_fm("bluesky", title="ignored"),
        "First post\n\n<!-- post -->\n\nSecond post\n",
    )
    post = lp.load_post(p)
    assert post.channel == "bluesky"
    assert post.wave == 1
    assert post.enabled is True
    assert post.scheduled_utc == "2026-12-17T14:00:00Z"
    assert post.parts == ["First post", "Second post"]


def test_parse_requires_front_matter(tmp_path):
    p = tmp_path / "x.md"
    p.write_text("no front matter", encoding="utf-8")
    with pytest.raises(lp.LaunchError):
        lp.load_post(p)


def test_unknown_channel_rejected(tmp_path):
    p = write_post(tmp_path, "a.md", base_fm("myspace"), "hi")
    with pytest.raises(lp.LaunchError):
        lp.load_post(p)


# ---------------------------------------------------------------- validation


def test_x_limit_counts_urls_as_23():
    url = "https://github.com/rubyrayjuntos/hermes-librarian/releases/tag/v1.8.0"
    text = "a" * (280 - 23 - 1) + " " + url
    assert lp.x_length(text) == 280
    assert lp.x_length(text + " b") == 282


def test_bluesky_graphemes():
    assert lp.grapheme_len("abc") == 3
    # family emoji with ZWJ is one grapheme
    assert lp.grapheme_len("\U0001F468\u200d\U0001F469\u200d\U0001F467") == 1
    assert lp.grapheme_len("e\u0301") == 1


def test_mastodon_counts_urls_as_23_and_mentions_without_domain():
    assert lp.mastodon_length("see https://example.com/" + "x" * 100) == len("see ") + 23
    assert lp.mastodon_length("hi @user@mastodon.social") == len("hi @user")


@pytest.mark.parametrize(
    "text",
    [
        "The official plugin",
        "Hermes Memory v1.8",
        "install the Hermes memory today",
        "cheaper than X",
        "10 times cheaper",
        "It beats the rest",
        "ahead of others",
        "state of the art",
        "close to Mastra",
        "accuracy_not_capped",
        "score 0.758",
        "score 0.825",
        "fully offline",
        "air-gapped",
        "no telemetry",
        "knowledge graph powers recall",
    ],
)
def test_never_say_detected(text):
    assert lp.find_never_say(text)


def test_repo_url_slug_is_exempt_from_never_say():
    assert lp.find_never_say("see https://github.com/rubyrayjuntos/hermes-librarian") == []
    assert lp.find_never_say("Hermes Memory at https://github.com/rubyrayjuntos/hermes-librarian")
    # The pre-rename URL (still reachable through GitHub's redirect) stays exempt too.
    assert lp.find_never_say("see https://github.com/rubyrayjuntos/hermes-" + "memory") == []
    assert lp.find_never_say("Hermes Memory at https://github.com/rubyrayjuntos/hermes-" + "memory")


def test_unofficial_is_allowed():
    assert lp.find_never_say("An unofficial community plugin") == []
    assert lp.find_never_say("The Hermes Librarian stores memories locally") == []


def test_placeholder_detected():
    assert lp.find_placeholders("see {REPO_URL} and {RELEASE_TAG}") == ["{REPO_URL}", "{RELEASE_TAG}"]
    assert lp.find_placeholders("plain {json: 1} text") == []


def test_validate_fails_on_over_limit(tmp_path):
    p = write_post(tmp_path, "x.md", base_fm("x"), "a" * 281)
    errs = lp.validate([lp.load_post(p)], VARS)
    assert any("280" in e for e in errs)


def test_validate_checks_title_for_never_say(tmp_path):
    p = write_post(tmp_path, "d.md", base_fm("discussion", title="Official launch"), "hello")
    errs = lp.validate([lp.load_post(p)], VARS)
    assert any("official" in e.lower() for e in errs)


def test_substitution_then_placeholder_check(tmp_path):
    p = write_post(tmp_path, "b.md", base_fm("bluesky"), "Get it: {REPO_URL}")
    post = lp.load_post(p)
    assert lp.validate([post], VARS) == []
    assert lp.validate([post], {}) != []


def test_disabled_posts_are_not_validated(tmp_path):
    p = write_post(tmp_path, "x.md", base_fm("x", enabled=False), "a" * 400 + " official {REPO_URL}")
    assert lp.validate([lp.load_post(p)], {}) == []


# ---------------------------------------------------------------- wave / live gating


def test_schedule_guard_only_on_target_date():
    assert lp.resolve_wave("schedule", None, "2027-01-07T14:05:00Z") == 2
    assert lp.resolve_wave("schedule", None, "2027-01-14T14:05:00Z") is None
    assert lp.resolve_wave("schedule", None, "2028-01-07T14:05:00Z") is None


def test_release_wave_requires_launch_tag():
    assert lp.resolve_wave("release", None, "2026-12-17T14:00:00Z", release_tag="v1.8.0") == 1
    assert lp.resolve_wave("release", None, "2026-12-17T14:00:00Z", release_tag="v1.8.1") is None


def test_dispatch_wave():
    assert lp.resolve_wave("workflow_dispatch", "2", "2026-12-15T00:00:00Z") == 2


@pytest.mark.parametrize(
    "event,dispatch_dry,launch_live,expect_live",
    [
        ("workflow_dispatch", "true", "true", False),
        ("workflow_dispatch", "false", "true", True),
        ("workflow_dispatch", "false", "", False),
        ("workflow_dispatch", "false", "false", False),
        ("workflow_dispatch", "", "true", False),  # missing input -> default dry
        ("release", "", "true", True),
        ("release", "", "", False),
        ("schedule", "", "true", True),
        ("schedule", "", "TRUE ", False),  # exact 'true' only
    ],
)
def test_live_gating(event, dispatch_dry, launch_live, expect_live):
    assert lp.is_live(event, dispatch_dry, launch_live) is expect_live


# ---------------------------------------------------------------- dry run


def make_launch_dir(tmp_path: Path) -> Path:
    d = tmp_path / "launch"
    d.mkdir()
    write_post(d, "discussion.md", base_fm("discussion", title="The Hermes Librarian v1.8.0"), "Body {REPO_URL}")
    write_post(d, "bluesky.md", base_fm("bluesky"), "Hello {REPO_URL}\n<!-- post -->\nSecond")
    write_post(d, "x.md", base_fm("x", enabled=False), "x post")
    write_post(d, "showhn.md", base_fm("showhn", title="Show HN: The Hermes Librarian"), "HN text")
    write_post(d, "mastodon-w2.md", base_fm("mastodon", wave=2), "wave two")
    return d


def run_main(args, env, http):
    out = []
    code = lp.main(args, env=env, http=http, out=out.append)
    return code, "\n".join(out)


def test_dry_run_renders_payloads_and_makes_no_writes(tmp_path):
    d = make_launch_dir(tmp_path)
    http = FakeHTTP()
    env = {
        "GITHUB_EVENT_NAME": "workflow_dispatch",
        "INPUT_WAVE": "1",
        "INPUT_DRY_RUN": "true",
        "LAUNCH_LIVE": "true",
        "GITHUB_REPOSITORY": "rubyrayjuntos/hermes-librarian",
        "LAUNCH_REPO_URL": VARS["REPO_URL"],
        "GITHUB_STEP_SUMMARY": str(tmp_path / "summary.md"),
    }
    code, out = run_main(["--launch-dir", str(d)], env, http)
    assert code == 0, out
    assert "DRY RUN" in out
    assert "app.bsky.feed.post" in out
    assert "createDiscussion" in out
    assert "https://github.com/rubyrayjuntos/hermes-librarian" in out
    assert "wave two" not in out  # wave 2 file not selected
    assert http.writes() == []
    summary = (tmp_path / "summary.md").read_text()
    assert "Show HN: The Hermes Librarian" in summary
    assert "HN text" in summary


def test_validation_failure_posts_nothing_even_when_live(tmp_path):
    d = make_launch_dir(tmp_path)
    write_post(d, "mastodon.md", base_fm("mastodon"), "The official thing")
    http = FakeHTTP()
    env = {
        "GITHUB_EVENT_NAME": "release",
        "RELEASE_TAG": "v1.8.0",
        "LAUNCH_LIVE": "true",
        "GITHUB_REPOSITORY": "rubyrayjuntos/hermes-librarian",
        "LAUNCH_REPO_URL": VARS["REPO_URL"],
        "GITHUB_TOKEN": "t",
    }
    code, out = run_main(["--launch-dir", str(d)], env, http)
    assert code != 0
    assert http.writes() == []


def test_schedule_off_date_exits_zero_without_calls(tmp_path):
    d = make_launch_dir(tmp_path)
    http = FakeHTTP()
    env = {
        "GITHUB_EVENT_NAME": "schedule",
        "LAUNCH_NOW_UTC": "2027-01-14T14:00:00Z",
        "LAUNCH_LIVE": "true",
    }
    code, out = run_main(["--launch-dir", str(d)], env, http)
    assert code == 0
    assert http.calls == []


# ---------------------------------------------------------------- live + idempotency


def gh_state_routes(existing_comments):
    """Routes for the state issue in our own repo."""
    return [
        ("GET", "/issues?labels=launch-state", 200, [{"number": 7, "title": lp.STATE_ISSUE_TITLE}]),
        ("GET", "/issues/7/comments", 200, existing_comments),
        ("POST", "/issues/7/comments", 201, {"id": 1}),
    ]


def live_env(**extra):
    env = {
        "GITHUB_EVENT_NAME": "release",
        "RELEASE_TAG": "v1.8.0",
        "LAUNCH_LIVE": "true",
        "GITHUB_REPOSITORY": "rubyrayjuntos/hermes-librarian",
        "LAUNCH_REPO_URL": VARS["REPO_URL"],
        "GITHUB_TOKEN": "ghtok",
        "BLUESKY_HANDLE": "ray.example",
        "BLUESKY_APP_PASSWORD": "pw",
        "MASTODON_BASE_URL": "https://mastodon.social",
        "MASTODON_ACCESS_TOKEN": "mtok",
    }
    env.update(extra)
    return env


def social_dir(tmp_path):
    d = tmp_path / "launch"
    d.mkdir()
    write_post(d, "bluesky.md", base_fm("bluesky"), "Hello {REPO_URL}\n<!-- post -->\nSecond post")
    write_post(d, "mastodon.md", base_fm("mastodon"), "Toot one\n<!-- post -->\nToot two")
    return d


def social_routes():
    counter = {"b": 0, "m": 0}

    def bsky(body):
        counter["b"] += 1
        return {"uri": f"at://did:plc:abc/app.bsky.feed.post/r{counter['b']}", "cid": f"cid{counter['b']}"}

    def mast(body):
        counter["m"] += 1
        return {"id": f"m{counter['m']}", "url": f"https://mastodon.social/@ray/{counter['m']}"}

    return [
        ("POST", "com.atproto.server.createSession", 200, {"accessJwt": "jwt", "did": "did:plc:abc"}),
        ("POST", "com.atproto.repo.createRecord", 200, bsky),
        ("POST", "/api/v1/statuses", 200, mast),
    ]


def test_live_posts_threads_and_records_state(tmp_path):
    d = social_dir(tmp_path)
    http = FakeHTTP(gh_state_routes([]) + social_routes())
    code, out = run_main(["--launch-dir", str(d)], live_env(), http)
    assert code == 0, out
    bsky = [c for c in http.calls if "createRecord" in c["url"]]
    assert len(bsky) == 2
    first = json.loads(bsky[0]["body"])
    assert first["collection"] == "app.bsky.feed.post"
    assert first["record"]["text"] == "Hello https://github.com/rubyrayjuntos/hermes-librarian"
    facets = first["record"]["facets"]
    assert facets[0]["features"][0]["uri"] == VARS["REPO_URL"]
    bs = first["record"]["text"].encode()
    assert bs[facets[0]["index"]["byteStart"]:facets[0]["index"]["byteEnd"]].decode() == VARS["REPO_URL"]
    second = json.loads(bsky[1]["body"])
    assert second["record"]["reply"]["parent"]["uri"].endswith("/r1")
    assert second["record"]["reply"]["root"]["uri"].endswith("/r1")

    mast = [c for c in http.calls if "/api/v1/statuses" in c["url"]]
    assert len(mast) == 2
    assert "in_reply_to_id" not in json.loads(mast[0]["body"])
    assert json.loads(mast[1]["body"])["in_reply_to_id"] == "m1"
    assert mast[0]["headers"].get("Idempotency-Key")

    recorded = [json.loads(c["body"])["body"] for c in http.calls if c["method"] == "POST" and c["url"].endswith("/issues/7/comments")]
    assert len(recorded) == 4
    assert any("launch-posted wave=1 channel=bluesky part=2" in r for r in recorded)


def test_rerun_skips_already_posted(tmp_path):
    d = social_dir(tmp_path)
    existing = [
        {"body": lp.state_marker(1, "bluesky", 1, "at://did:plc:abc/app.bsky.feed.post/r1", "cid1")},
        {"body": lp.state_marker(1, "bluesky", 2, "at://did:plc:abc/app.bsky.feed.post/r2", "cid2")},
        {"body": lp.state_marker(1, "mastodon", 1, "m1", "")},
        {"body": lp.state_marker(1, "mastodon", 2, "m2", "")},
    ]
    http = FakeHTTP(gh_state_routes(existing) + social_routes())
    code, out = run_main(["--launch-dir", str(d)], live_env(), http)
    assert code == 0, out
    assert not [c for c in http.calls if "createRecord" in c["url"]]
    assert not [c for c in http.calls if "/api/v1/statuses" in c["url"]]


def test_partial_thread_resumes_as_reply(tmp_path):
    d = social_dir(tmp_path)
    existing = [{"body": lp.state_marker(1, "mastodon", 1, "m1", "")}]
    http = FakeHTTP(gh_state_routes(existing) + social_routes())
    code, out = run_main(["--launch-dir", str(d)], live_env(), http)
    assert code == 0, out
    mast = [c for c in http.calls if "/api/v1/statuses" in c["url"]]
    assert len(mast) == 1
    assert json.loads(mast[0]["body"])["in_reply_to_id"] == "m1"


def test_missing_state_issue_is_created_live(tmp_path):
    d = social_dir(tmp_path)
    routes = [
        ("GET", "/issues?labels=launch-state", 200, []),
        ("POST", "/repos/rubyrayjuntos/hermes-librarian/issues", 201, {"number": 9}),
        ("GET", "/issues/9/comments", 200, []),
        ("POST", "/issues/9/comments", 201, {"id": 1}),
    ] + social_routes()
    http = FakeHTTP(routes)
    code, out = run_main(["--launch-dir", str(d)], live_env(), http)
    assert code == 0, out
    assert [c for c in http.calls if c["method"] == "POST" and c["url"].endswith("/hermes-librarian/issues")]


def test_missing_credentials_fail_before_any_post(tmp_path):
    d = social_dir(tmp_path)
    http = FakeHTTP(gh_state_routes([]) + social_routes())
    env = live_env()
    del env["MASTODON_ACCESS_TOKEN"]
    code, out = run_main(["--launch-dir", str(d)], env, http)
    assert code != 0
    assert not [c for c in http.calls if "createRecord" in c["url"]]
    assert not [c for c in http.calls if "/api/v1/statuses" in c["url"]]


def test_discussion_live_creates_and_pins(tmp_path):
    d = tmp_path / "launch"
    d.mkdir()
    write_post(d, "discussion.md", base_fm("discussion", title="Launch title", category="Announcements"), "Body")

    def gql(body):
        q = json.loads(body)["query"]
        if "discussionCategories" in q:
            return {"data": {"repository": {"id": "R1", "discussionCategories": {"nodes": [{"id": "C1", "name": "Announcements"}]}, "discussions": {"nodes": [], "pageInfo": {"hasNextPage": False}}}}}
        if "createDiscussion" in q:
            return {"data": {"createDiscussion": {"discussion": {"id": "D1", "url": "https://github.com/x/y/discussions/1"}}}}
        if "pinDiscussion" in q:
            return {"data": {"pinDiscussion": {"discussion": {"id": "D1", "isPinned": True}}}}
        return {"data": {}}

    http = FakeHTTP(gh_state_routes([]) + [("POST", "/graphql", 200, gql)])
    code, out = run_main(["--launch-dir", str(d)], live_env(), http)
    assert code == 0, out
    qs = [json.loads(c["body"])["query"] for c in http.calls if "/graphql" in c["url"]]
    assert any("createDiscussion" in q for q in qs)
    assert any("pinDiscussion" in q for q in qs)


def test_discussion_existing_title_not_duplicated(tmp_path):
    d = tmp_path / "launch"
    d.mkdir()
    write_post(d, "discussion.md", base_fm("discussion", title="Launch title"), "Body")

    def gql(body):
        q = json.loads(body)["query"]
        if "discussionCategories" in q:
            return {"data": {"repository": {"id": "R1", "discussionCategories": {"nodes": [{"id": "C1", "name": "Announcements"}]}, "discussions": {"nodes": [{"id": "D0", "title": "Launch title", "url": "u"}], "pageInfo": {"hasNextPage": False}}}}}
        raise AssertionError("must not create")

    http = FakeHTTP(gh_state_routes([]) + [("POST", "/graphql", 200, gql)])
    code, out = run_main(["--launch-dir", str(d)], live_env(), http)
    assert code == 0, out


def test_awesome_issue_live(tmp_path):
    d = tmp_path / "launch"
    d.mkdir()
    write_post(d, "awesome.md", base_fm("awesome", title='"[Submission]: The Hermes Librarian"'), "Issue body")
    routes = gh_state_routes([]) + [
        ("GET", "/user", 200, {"login": "rubyrayjuntos"}),
        ("GET", "/repos/0xNyk/awesome-hermes-agent/issues?", 200, []),
        ("POST", "/repos/0xNyk/awesome-hermes-agent/issues", 201, {"html_url": "https://github.com/0xNyk/awesome-hermes-agent/issues/900", "number": 900}),
    ]
    http = FakeHTTP(routes)
    code, out = run_main(["--launch-dir", str(d)], live_env(LAUNCH_EXTERNAL_PAT="pat"), http)
    assert code == 0, out
    created = [c for c in http.calls if c["method"] == "POST" and c["url"].endswith("/0xNyk/awesome-hermes-agent/issues")]
    assert len(created) == 1
    assert created[0]["headers"]["Authorization"] == "Bearer pat"


def test_marketplace_pr_live_creates_branch_file_and_pr(tmp_path):
    d = tmp_path / "launch"
    d.mkdir()
    write_post(
        d,
        "marketplace.md",
        base_fm("marketplace", title='"catalog: add hermes-librarian"'),
        "PR body\n\n<!-- file plugin-catalog/hermes-librarian.yaml -->\nname: hermes-librarian\nsha: {RELEASE_SHA}\n",
    )
    routes = gh_state_routes([]) + [
        ("GET", "/user", 200, {"login": "rubyrayjuntos"}),
        ("GET", "/repos/NousResearch/hermes-agent/pulls?", 200, []),
        ("POST", "/repos/NousResearch/hermes-agent/forks", 202, {"full_name": "rubyrayjuntos/hermes-agent"}),
        ("GET", "/repos/rubyrayjuntos/hermes-agent/git/ref/heads/", 200, {"object": {"sha": "f" * 40}}),
        ("GET", "/repos/NousResearch/hermes-agent/git/ref/heads/main", 200, {"object": {"sha": "e" * 40}}),
        ("POST", "/repos/rubyrayjuntos/hermes-agent/git/refs", 201, {}),
        ("PUT", "/repos/rubyrayjuntos/hermes-agent/contents/", 201, {}),
        ("POST", "/repos/NousResearch/hermes-agent/pulls", 201, {"html_url": "https://github.com/NousResearch/hermes-agent/pull/1", "number": 1}),
    ]
    http = FakeHTTP(routes)
    env = live_env(LAUNCH_EXTERNAL_PAT="pat", RELEASE_SHA="a" * 40)
    code, out = run_main(["--launch-dir", str(d)], env, http)
    assert code == 0, out
    put = [c for c in http.calls if c["method"] == "PUT"][0]
    import base64

    content = base64.b64decode(json.loads(put["body"])["content"]).decode()
    assert "sha: " + "a" * 40 in content
    pr = [c for c in http.calls if c["method"] == "POST" and c["url"].endswith("/NousResearch/hermes-agent/pulls")][0]
    body = json.loads(pr["body"])
    assert body["head"].startswith("rubyrayjuntos:")
    assert body["base"] == "main"


def test_x_oauth1_header_shape():
    h = lp.oauth1_header(
        "POST",
        "https://api.x.com/2/tweets",
        "ck",
        "cs",
        "tk",
        "ts",
        nonce="n",
        timestamp="1",
    )
    assert h.startswith("OAuth ")
    assert "oauth_signature=" in h
    assert "cs" not in h and "ts\"" not in h


def test_repo_examples_are_disabled_and_parse():
    d = ROOT / "launch"
    files = sorted(d.glob("*.md"))
    assert files, "launch/ examples missing"
    for f in files:
        if f.name.lower() == "readme.md":
            continue
        p = lp.load_post(f)
        assert p.enabled is False, f"{f.name} must ship disabled"
