#!/usr/bin/env python3
"""Launch posting driver for The Hermes Librarian (see launch/README.md).

Reads ``launch/*.md`` (one file per channel, YAML front matter), validates the
posts of one wave, then either renders the request payloads (dry run, the
default) or posts them and records each posted part in a state issue so a
re-run never double-posts.

Live posting requires the repository variable LAUNCH_LIVE to be exactly
``true`` AND, for workflow_dispatch, the ``dry_run`` input to be ``false``.

Standard library only (plus PyYAML, a runtime dependency of the project).
Secrets are read from the environment and never printed.
"""
from __future__ import annotations

import argparse
import base64
import datetime as dt
import hashlib
import hmac
import json
import os
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import yaml

GITHUB_API = "https://api.github.com"
BLUESKY_PDS = "https://bsky.social"
X_TWEETS = "https://api.x.com/2/tweets"

LAUNCH_TAG = "v1.8.0"
WAVE2_DATE = "2027-01-07"

AUTOMATED = ("discussion", "awesome", "marketplace", "bluesky", "mastodon", "x")
MANUAL = ("showhn", "discord", "reddit")
CHANNELS = AUTOMATED + MANUAL
SOCIAL_LIMITS = {"x": 280, "bluesky": 300, "mastodon": 500}

DEFAULT_TARGETS = {
    "awesome": "0xNyk/awesome-hermes-agent",
    "marketplace": "NousResearch/hermes-agent",
}

STATE_LABEL = "launch-state"
STATE_ISSUE_TITLE = "Launch posting state (managed by launch.yml, do not edit)"
MARKER_RE = re.compile(
    r"<!--\s*launch-posted wave=(\d+) channel=([a-z]+) part=(\d+)\s*-->"
)

PART_SEP = re.compile(r"^\s*<!--\s*post\s*-->\s*$", re.M)
FILE_SEP = re.compile(r"^\s*<!--\s*file\s+(\S+)\s*-->\s*$", re.M)

PLACEHOLDER_RE = re.compile(r"\{[A-Z][A-Z0-9_]*\}")
URL_RE = re.compile(r"https?://[^\s<>\"']+")

# (label, compiled regex). "official" is allowed only inside "unofficial".
NEVER_SAY: list[tuple[str, re.Pattern[str]]] = [
    ("official", re.compile(r"(?<!un)official", re.I)),
    ("Hermes Memory (as a name)", re.compile(r"hermes[\s\-_]+memory", re.I)),
    ("cheaper than", re.compile(r"cheaper\s+than", re.I)),
    ("times cheaper", re.compile(r"times\s+cheaper", re.I)),
    ("beats", re.compile(r"\bbeats\b", re.I)),
    ("ahead of", re.compile(r"ahead\s+of", re.I)),
    ("state of the art", re.compile(r"state[\s\-]of[\s\-]the[\s\-]art", re.I)),
    ("close to Mastra", re.compile(r"close\s+to\s+mastra", re.I)),
    ("accuracy_not_capped", re.compile(r"accuracy_not_capped", re.I)),
    ("0.758", re.compile(r"0\.758")),
    ("0.825", re.compile(r"0\.825")),
    ("fully offline", re.compile(r"fully[\s\-]offline", re.I)),
    ("air-gapped", re.compile(r"air[\s\-]?gapped", re.I)),
    ("telemetry", re.compile(r"telemetry", re.I)),
    ("knowledge graph powers recall", re.compile(r"knowledge\s+graph\s+powers\s+recall", re.I)),
]


class LaunchError(Exception):
    pass


@dataclass
class Response:
    status: int
    data: Any


Http = Callable[..., Response]


def urllib_http(method: str, url: str, headers: dict | None = None, body: Any = None) -> Response:
    data = None
    hdrs = dict(headers or {})
    if body is not None:
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        hdrs.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, method=method, headers=hdrs)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            raw = r.read()
            status = r.status
    except urllib.error.HTTPError as e:
        raw = e.read()
        status = e.code
    try:
        parsed = json.loads(raw.decode() or "null")
    except (ValueError, UnicodeDecodeError):
        parsed = raw.decode(errors="replace")
    return Response(status, parsed)


# ------------------------------------------------------------------ parsing


@dataclass
class Post:
    path: Path
    channel: str
    wave: int
    scheduled_utc: str
    enabled: bool
    meta: dict
    parts: list[str]
    files: dict[str, str] = field(default_factory=dict)

    @property
    def title(self) -> str:
        return str(self.meta.get("title", "") or "")


def _as_bool(v: Any) -> bool:
    if isinstance(v, bool):
        return v
    return str(v).strip().lower() == "true"


def load_post(path: Path) -> Post:
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---"):
        raise LaunchError(f"{path.name}: missing YAML front matter")
    m = re.match(r"^---\s*\n(.*?)\n---\s*\n?(.*)$", text, re.S)
    if not m:
        raise LaunchError(f"{path.name}: unterminated front matter")
    meta = yaml.safe_load(m.group(1)) or {}
    if not isinstance(meta, dict):
        raise LaunchError(f"{path.name}: front matter must be a mapping")
    for key in ("channel", "wave", "scheduled_utc", "enabled"):
        if key not in meta:
            raise LaunchError(f"{path.name}: front matter missing '{key}'")
    channel = str(meta["channel"]).strip().lower()
    if channel not in CHANNELS:
        raise LaunchError(f"{path.name}: unknown channel '{channel}'")
    try:
        wave = int(meta["wave"])
    except (TypeError, ValueError) as e:
        raise LaunchError(f"{path.name}: wave must be 1 or 2") from e
    if wave not in (1, 2):
        raise LaunchError(f"{path.name}: wave must be 1 or 2")
    sched = meta["scheduled_utc"]
    if isinstance(sched, dt.datetime):
        sched = sched.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    sched = str(sched)
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2})?Z", sched):
        raise LaunchError(f"{path.name}: scheduled_utc must be UTC like 2026-12-17T14:00:00Z")
    body = m.group(2)
    files: dict[str, str] = {}
    if channel == "marketplace":
        chunks = FILE_SEP.split(body)
        body = chunks[0]
        for i in range(1, len(chunks), 2):
            files[chunks[i]] = chunks[i + 1].strip("\n") + "\n"
    parts = [p.strip() for p in PART_SEP.split(body)]
    parts = [p for p in parts if p]
    return Post(path, channel, wave, sched, _as_bool(meta["enabled"]), meta, parts, files)


def load_dir(d: Path) -> list[Post]:
    posts = []
    for p in sorted(d.glob("*.md")):
        if p.name.lower() == "readme.md":
            continue
        posts.append(load_post(p))
    return posts


# --------------------------------------------------------------- validation


def find_never_say(text: str) -> list[str]:
    # URLs are exempt: the pre-rename repo URL (the former hermes-memory repository,
    # redirected by GitHub since 2026-12-15) contains "hermes-memory".
    text = URL_RE.sub(" ", text)
    return [label for label, rx in NEVER_SAY if rx.search(text)]


def find_placeholders(text: str) -> list[str]:
    return PLACEHOLDER_RE.findall(text)


def substitute(text: str, variables: dict[str, str]) -> str:
    def rep(m: re.Match[str]) -> str:
        key = m.group(0)[1:-1]
        val = variables.get(key)
        return val if val else m.group(0)

    return PLACEHOLDER_RE.sub(rep, text)


def _strip_url_tail(u: str) -> str:
    return u.rstrip(".,;:!?)]}")


def x_length(text: str) -> int:
    """X counts every URL as 23 and most characters as 1 (CJK/emoji as 2)."""
    urls = [_strip_url_tail(u) for u in URL_RE.findall(text)]
    rest = text
    for u in urls:
        rest = rest.replace(u, "", 1)
    n = 23 * len(urls)
    for ch in rest:
        o = ord(ch)
        n += 1 if (o <= 4351 or 8192 <= o <= 8205 or 8208 <= o <= 8223 or 8242 <= o <= 8247) else 2
    return n


def _is_extend(ch: str) -> bool:
    o = ord(ch)
    return (
        unicodedata.combining(ch) != 0
        or unicodedata.category(ch) in ("Mn", "Me", "Mc")
        or o in (0x200D, 0xFE0E, 0xFE0F, 0x20E3)
        or 0x1F3FB <= o <= 0x1F3FF
        or 0xE0020 <= o <= 0xE007F
    )


def grapheme_len(text: str) -> int:
    """Approximate extended grapheme cluster count (Bluesky's 300 limit)."""
    count = 0
    prev_zwj = False
    ri_run = 0
    for ch in text:
        o = ord(ch)
        if _is_extend(ch) and count:
            prev_zwj = o == 0x200D
            continue
        if prev_zwj:
            prev_zwj = False
            continue
        if 0x1F1E6 <= o <= 0x1F1FF:
            ri_run += 1
            if ri_run % 2 == 0:
                continue
            count += 1
            continue
        ri_run = 0
        count += 1
    return count


def mastodon_length(text: str) -> int:
    """Mastodon counts every URL as 23 and drops the domain of @user@domain."""
    urls = [_strip_url_tail(u) for u in URL_RE.findall(text)]
    rest = text
    for u in urls:
        rest = rest.replace(u, "", 1)
    rest = re.sub(r"(@\w+)@\w+(\.\w+)+", r"\1", rest)
    return len(rest) + 23 * len(urls)


def measure(channel: str, text: str) -> int:
    if channel == "x":
        return x_length(text)
    if channel == "bluesky":
        return grapheme_len(text)
    return mastodon_length(text)


def validate(posts: list[Post], variables: dict[str, str]) -> list[str]:
    """Return a list of errors for the enabled posts (already substituted or not)."""
    errors: list[str] = []
    for p in posts:
        if not p.enabled:
            continue
        name = p.path.name
        texts = [("title", p.title)] + [(f"part {i}", t) for i, t in enumerate(p.parts, 1)]
        texts += [(f"file {k}", v) for k, v in p.files.items()]
        if not p.parts:
            errors.append(f"{name}: empty body")
        if p.channel in ("discussion", "awesome", "marketplace", "showhn") and not p.title:
            errors.append(f"{name}: '{p.channel}' needs a title in front matter")
        if p.channel == "marketplace" and not p.files:
            errors.append(f"{name}: marketplace PR needs a '<!-- file path -->' section")
        for where, raw in texts:
            t = substitute(raw, variables)
            for term in find_never_say(t):
                errors.append(f"{name} {where}: never-say term '{term}'")
            for ph in find_placeholders(t):
                errors.append(f"{name} {where}: unresolved placeholder {ph}")
            if p.channel in SOCIAL_LIMITS and where.startswith("part"):
                n = measure(p.channel, t)
                if n > SOCIAL_LIMITS[p.channel]:
                    errors.append(
                        f"{name} {where}: {n} chars exceeds {p.channel} limit {SOCIAL_LIMITS[p.channel]}"
                    )
    return errors


# -------------------------------------------------------------- gating


def resolve_wave(
    event: str, dispatch_wave: str | None, now_utc: str, release_tag: str | None = None
) -> int | None:
    if event == "schedule":
        return 2 if now_utc.startswith(WAVE2_DATE) else None
    if event == "release":
        return 1 if (release_tag or "") == LAUNCH_TAG else None
    if event == "workflow_dispatch":
        w = str(dispatch_wave or "").strip()
        if w not in ("1", "2"):
            raise LaunchError("workflow_dispatch needs wave 1 or 2")
        return int(w)
    raise LaunchError(f"unsupported event '{event}'")


def is_live(event: str, dispatch_dry_run: str | None, launch_live: str | None) -> bool:
    if launch_live != "true":
        return False
    if event == "workflow_dispatch":
        return dispatch_dry_run == "false"
    return event in ("release", "schedule")


# -------------------------------------------------------------- state


def state_marker(wave: int, channel: str, part: int, ident: str, cid: str = "") -> str:
    lines = [f"<!-- launch-posted wave={wave} channel={channel} part={part} -->", f"id: {ident}"]
    if cid:
        lines.append(f"cid: {cid}")
    return "\n".join(lines)


def parse_state(comments: list[dict]) -> dict[tuple[int, str, int], dict[str, str]]:
    state: dict[tuple[int, str, int], dict[str, str]] = {}
    for c in comments:
        body = c.get("body") or ""
        m = MARKER_RE.search(body)
        if not m:
            continue
        ident = re.search(r"^id:\s*(.*)$", body, re.M)
        cid = re.search(r"^cid:\s*(.*)$", body, re.M)
        state[(int(m.group(1)), m.group(2), int(m.group(3)))] = {
            "id": ident.group(1).strip() if ident else "",
            "cid": cid.group(1).strip() if cid else "",
        }
    return state


class GitHub:
    def __init__(self, http: Http, token: str, repo: str):
        self.http = http
        self.token = token
        self.repo = repo

    def call(self, method: str, path: str, body: Any = None, token: str | None = None) -> Response:
        url = path if path.startswith("http") else GITHUB_API + path
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "hermes-librarian-launch",
        }
        tok = token if token is not None else self.token
        if tok:
            headers["Authorization"] = f"Bearer {tok}"
        return self.http(method, url, headers=headers, body=body)

    def graphql(self, query: str, variables: dict) -> dict:
        r = self.call("POST", "/graphql", {"query": query, "variables": variables})
        if r.status != 200 or not isinstance(r.data, dict) or r.data.get("errors"):
            raise LaunchError(f"GraphQL error (HTTP {r.status}): {json.dumps(r.data)[:500]}")
        return r.data["data"]

    def paged(self, path: str, token: str | None = None) -> list[dict]:
        out: list[dict] = []
        sep = "&" if "?" in path else "?"
        page = 1
        while True:
            r = self.call("GET", f"{path}{sep}per_page=100&page={page}", token=token)
            if r.status != 200 or not isinstance(r.data, list):
                raise LaunchError(f"GET {path} failed: HTTP {r.status}")
            out.extend(r.data)
            if len(r.data) < 100:
                return out
            page += 1

    # state issue ---------------------------------------------------------
    def find_state_issue(self) -> int | None:
        items = self.paged(f"/repos/{self.repo}/issues?labels={STATE_LABEL}&state=all")
        for it in items:
            if it.get("title") == STATE_ISSUE_TITLE and "pull_request" not in it:
                return int(it["number"])
        return None

    def load_state(self, create: bool) -> tuple[int | None, dict]:
        num = self.find_state_issue()
        if num is None and create:
            r = self.call(
                "POST",
                f"/repos/{self.repo}/issues",
                {
                    "title": STATE_ISSUE_TITLE,
                    "labels": [STATE_LABEL],
                    "body": "Records what launch.yml has posted. Each comment is one posted part. "
                    "Do not delete comments; deleting one allows that part to be posted again.",
                },
            )
            if r.status != 201:
                raise LaunchError(f"could not create state issue: HTTP {r.status}")
            num = int(r.data["number"])
        if num is None:
            return None, {}
        return num, parse_state(self.paged(f"/repos/{self.repo}/issues/{num}/comments"))

    def record(self, num: int, wave: int, channel: str, part: int, ident: str, cid: str = "") -> None:
        r = self.call(
            "POST",
            f"/repos/{self.repo}/issues/{num}/comments",
            {"body": state_marker(wave, channel, part, ident, cid)},
        )
        if r.status != 201:
            raise LaunchError(
                f"posted {channel} part {part} but could not record it (HTTP {r.status}); "
                "stopping so a re-run cannot double-post blindly"
            )


# -------------------------------------------------------------- channels


def _need(env: dict, *names: str) -> list[str]:
    return [n for n in names if not env.get(n)]


def required_secrets(posts: list[Post]) -> list[str]:
    req = ["GITHUB_TOKEN"]
    chans = {p.channel for p in posts if p.enabled}
    if chans & {"awesome", "marketplace"}:
        req.append("LAUNCH_EXTERNAL_PAT")
    if "bluesky" in chans:
        req += ["BLUESKY_HANDLE", "BLUESKY_APP_PASSWORD"]
    if "mastodon" in chans:
        req += ["MASTODON_BASE_URL", "MASTODON_ACCESS_TOKEN"]
    if "x" in chans:
        req += ["X_API_KEY", "X_API_SECRET", "X_ACCESS_TOKEN", "X_ACCESS_TOKEN_SECRET"]
    return req


# Bluesky facets ----------------------------------------------------------


def bluesky_facets(text: str) -> list[dict]:
    facets = []
    for m in URL_RE.finditer(text):
        url = _strip_url_tail(m.group(0))
        start = len(text[: m.start()].encode())
        facets.append(
            {
                "index": {"byteStart": start, "byteEnd": start + len(url.encode())},
                "features": [{"$type": "app.bsky.richtext.facet#link", "uri": url}],
            }
        )
    for m in re.finditer(r"(^|\s)(#[^\s#]+)", text):
        tag = m.group(2)[1:].rstrip(".,;:!?)")
        if not tag:
            continue
        start = len(text[: m.start(2)].encode())
        facets.append(
            {
                "index": {"byteStart": start, "byteEnd": start + len(("#" + tag).encode())},
                "features": [{"$type": "app.bsky.richtext.facet#tag", "tag": tag}],
            }
        )
    return facets


class BlueskySession:
    def __init__(self, http: Http, env: dict):
        self.http = http
        self.env = env
        self.jwt = ""
        self.did = ""

    def login(self) -> None:
        if self.jwt:
            return
        r = self.http(
            "POST",
            f"{BLUESKY_PDS}/xrpc/com.atproto.server.createSession",
            headers={},
            body={"identifier": self.env["BLUESKY_HANDLE"], "password": self.env["BLUESKY_APP_PASSWORD"]},
        )
        if r.status != 200:
            raise LaunchError(f"Bluesky login failed: HTTP {r.status}")
        self.jwt = r.data["accessJwt"]
        self.did = r.data["did"]


def bluesky_payload(did: str, text: str, reply: dict | None) -> dict:
    rec: dict[str, Any] = {
        "$type": "app.bsky.feed.post",
        "text": text,
        "createdAt": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z",
    }
    facets = bluesky_facets(text)
    if facets:
        rec["facets"] = facets
    if reply:
        rec["reply"] = reply
    return {"repo": did, "collection": "app.bsky.feed.post", "record": rec}


# X OAuth 1.0a ------------------------------------------------------------


def _q(s: str) -> str:
    return urllib.parse.quote(str(s), safe="-._~")


def oauth1_header(
    method: str,
    url: str,
    ck: str,
    cs: str,
    tk: str,
    ts: str,
    nonce: str | None = None,
    timestamp: str | None = None,
) -> str:
    params = {
        "oauth_consumer_key": ck,
        "oauth_nonce": nonce or uuid.uuid4().hex,
        "oauth_signature_method": "HMAC-SHA1",
        "oauth_timestamp": timestamp or str(int(time.time())),
        "oauth_token": tk,
        "oauth_version": "1.0",
    }
    base_params = "&".join(f"{_q(k)}={_q(v)}" for k, v in sorted(params.items()))
    base = "&".join([method.upper(), _q(url), _q(base_params)])
    key = f"{_q(cs)}&{_q(ts)}".encode()
    sig = base64.b64encode(hmac.new(key, base.encode(), hashlib.sha1).digest()).decode()
    params["oauth_signature"] = sig
    return "OAuth " + ", ".join(f'{_q(k)}="{_q(v)}"' for k, v in sorted(params.items()))


# -------------------------------------------------------------- runner


@dataclass
class Ctx:
    env: dict
    http: Http
    gh: GitHub
    live: bool
    wave: int
    variables: dict[str, str]
    state_issue: int | None
    state: dict
    log: Callable[[str], None]
    summary: list[str]
    bsky: BlueskySession | None = None


def _parts(p: Post, variables: dict[str, str]) -> list[str]:
    return [substitute(t, variables) for t in p.parts]


def post_discussion(ctx: Ctx, p: Post) -> None:
    title = substitute(p.title, ctx.variables)
    body = _parts(p, ctx.variables)[0]
    category = str(p.meta.get("category", "Announcements"))
    query = """query($owner:String!,$name:String!,$cat:String!){repository(owner:$owner,name:$name){id
      discussionCategories(first:25){nodes{id name}}
      discussions(first:100, orderBy:{field:CREATED_AT, direction:DESC}){nodes{id title url}}}}"""
    owner, name = ctx.gh.repo.split("/", 1)
    payload = {
        "query": "mutation($r:ID!,$c:ID!,$t:String!,$b:String!){createDiscussion(input:{repositoryId:$r,categoryId:$c,title:$t,body:$b}){discussion{id url}}}",
        "variables": {"repositoryId": "<repo>", "categoryId": f"<{category}>", "title": title, "body": body},
    }
    if not ctx.live:
        ctx.log("  DRY RUN discussion -> POST /graphql createDiscussion")
        ctx.log("  " + json.dumps(payload, indent=2, ensure_ascii=False).replace("\n", "\n  "))
        ctx.log("  DRY RUN discussion -> POST /graphql pinDiscussion (warning only if it fails)")
        return
    if (ctx.wave, "discussion", 1) in ctx.state:
        ctx.log("  discussion: already posted (state issue), skipping")
        return
    data = ctx.gh.graphql(query, {"owner": owner, "name": name, "cat": category})["repository"]
    cats = {c["name"]: c["id"] for c in data["discussionCategories"]["nodes"]}
    if category not in cats:
        raise LaunchError(f"discussion category '{category}' not found")
    existing = [d for d in data["discussions"]["nodes"] if d["title"].strip() == title.strip()]
    if existing:
        ctx.log(f"  discussion: a discussion titled '{title}' already exists ({existing[0]['url']}); recording and skipping")
        ctx.gh.record(ctx.state_issue, ctx.wave, "discussion", 1, existing[0]["url"])
        return
    created = ctx.gh.graphql(
        payload["query"],
        {"repositoryId": data["id"], "categoryId": cats[category], "title": title, "body": body},
    )["createDiscussion"]["discussion"]
    ctx.gh.record(ctx.state_issue, ctx.wave, "discussion", 1, created["url"])
    ctx.log(f"  discussion posted: {created['url']}")
    try:
        ctx.gh.graphql(
            "mutation($d:ID!){pinDiscussion(input:{discussionId:$d}){discussion{id isPinned}}}",
            {"d": created["id"]},
        )
        ctx.log("  discussion pinned")
    except LaunchError as e:
        ctx.log(f"  ::warning::could not pin discussion: {e}")


def post_awesome(ctx: Ctx, p: Post) -> None:
    target = str(p.meta.get("target_repo") or DEFAULT_TARGETS["awesome"])
    title = substitute(p.title, ctx.variables)
    body = _parts(p, ctx.variables)[0]
    labels = p.meta.get("labels") or []
    payload: dict[str, Any] = {"title": title, "body": body}
    if labels:
        payload["labels"] = labels
    if not ctx.live:
        ctx.log(f"  DRY RUN awesome -> POST {GITHUB_API}/repos/{target}/issues")
        ctx.log("  " + json.dumps(payload, indent=2, ensure_ascii=False).replace("\n", "\n  "))
        return
    if (ctx.wave, "awesome", 1) in ctx.state:
        ctx.log("  awesome: already posted (state issue), skipping")
        return
    pat = ctx.env["LAUNCH_EXTERNAL_PAT"]
    me = ctx.gh.call("GET", "/user", token=pat)
    if me.status != 200:
        raise LaunchError(f"could not identify PAT user: HTTP {me.status}")
    login = me.data["login"]
    existing = [
        i
        for i in ctx.gh.paged(f"/repos/{target}/issues?state=all&creator={login}", token=pat)
        if i.get("title", "").strip() == title.strip()
    ]
    if existing:
        ctx.log(f"  awesome: issue already exists ({existing[0]['html_url']}); recording and skipping")
        ctx.gh.record(ctx.state_issue, ctx.wave, "awesome", 1, existing[0]["html_url"])
        return
    r = ctx.gh.call("POST", f"/repos/{target}/issues", payload, token=pat)
    if r.status != 201:
        raise LaunchError(f"awesome issue failed: HTTP {r.status}")
    ctx.gh.record(ctx.state_issue, ctx.wave, "awesome", 1, r.data["html_url"])
    ctx.log(f"  awesome issue posted: {r.data['html_url']}")


def post_marketplace(ctx: Ctx, p: Post) -> None:
    target = str(p.meta.get("target_repo") or DEFAULT_TARGETS["marketplace"])
    base = str(p.meta.get("base_branch", "main"))
    title = substitute(p.title, ctx.variables)
    body = _parts(p, ctx.variables)[0]
    files = {k: substitute(v, ctx.variables) for k, v in p.files.items()}
    branch = str(p.meta.get("branch") or f"launch-hermes-librarian-w{ctx.wave}")
    if not ctx.live:
        ctx.log(f"  DRY RUN marketplace -> POST {GITHUB_API}/repos/{target}/forks")
        ctx.log(f"  DRY RUN marketplace -> create branch '{branch}' in the fork from {target}:{base}")
        for k, v in files.items():
            ctx.log(f"  DRY RUN marketplace -> PUT contents/{k} on the fork branch:")
            ctx.log("    " + v.replace("\n", "\n    ").rstrip())
        pr = {"title": title, "body": body, "head": f"<fork-owner>:{branch}", "base": base}
        ctx.log(f"  DRY RUN marketplace -> POST {GITHUB_API}/repos/{target}/pulls")
        ctx.log("  " + json.dumps(pr, indent=2, ensure_ascii=False).replace("\n", "\n  "))
        return
    if (ctx.wave, "marketplace", 1) in ctx.state:
        ctx.log("  marketplace: already posted (state issue), skipping")
        return
    pat = ctx.env["LAUNCH_EXTERNAL_PAT"]
    me = ctx.gh.call("GET", "/user", token=pat)
    if me.status != 200:
        raise LaunchError(f"could not identify PAT user: HTTP {me.status}")
    login = me.data["login"]
    prs = ctx.gh.paged(f"/repos/{target}/pulls?state=all", token=pat)
    mine = [
        pr
        for pr in prs
        if (pr.get("head") or {}).get("ref") == branch and ((pr.get("user") or {}).get("login") == login)
    ]
    if mine:
        ctx.log(f"  marketplace: PR already exists ({mine[0]['html_url']}); recording and skipping")
        ctx.gh.record(ctx.state_issue, ctx.wave, "marketplace", 1, mine[0]["html_url"])
        return
    fork = ctx.gh.call("POST", f"/repos/{target}/forks", {}, token=pat)
    if fork.status not in (200, 202):
        raise LaunchError(f"fork failed: HTTP {fork.status}")
    fork_repo = fork.data.get("full_name") or f"{login}/{target.split('/')[1]}"
    up = ctx.gh.call("GET", f"/repos/{target}/git/ref/heads/{base}", token=pat)
    if up.status != 200:
        raise LaunchError(f"cannot read {target}:{base}: HTTP {up.status}")
    base_sha = up.data["object"]["sha"]
    for _ in range(30):
        ref = ctx.gh.call("GET", f"/repos/{fork_repo}/git/ref/heads/{base}", token=pat)
        if ref.status == 200:
            break
        time.sleep(2)
    else:
        raise LaunchError("fork not ready")
    mk = ctx.gh.call(
        "POST", f"/repos/{fork_repo}/git/refs", {"ref": f"refs/heads/{branch}", "sha": base_sha}, token=pat
    )
    if mk.status not in (201, 422):
        raise LaunchError(f"cannot create branch: HTTP {mk.status}")
    for path, content in files.items():
        put: dict[str, Any] = {
            "message": f"catalog: add {Path(path).stem}",
            "content": base64.b64encode(content.encode()).decode(),
            "branch": branch,
        }
        cur = ctx.gh.call("GET", f"/repos/{fork_repo}/contents/{path}?ref={branch}", token=pat)
        if cur.status == 200 and isinstance(cur.data, dict):
            put["sha"] = cur.data["sha"]
        r = ctx.gh.call("PUT", f"/repos/{fork_repo}/contents/{path}", put, token=pat)
        if r.status not in (200, 201):
            raise LaunchError(f"cannot write {path}: HTTP {r.status}")
    pr = ctx.gh.call(
        "POST",
        f"/repos/{target}/pulls",
        {"title": title, "body": body, "head": f"{fork_repo.split('/')[0]}:{branch}", "base": base},
        token=pat,
    )
    if pr.status != 201:
        raise LaunchError(f"cannot open PR: HTTP {pr.status}")
    ctx.gh.record(ctx.state_issue, ctx.wave, "marketplace", 1, pr.data["html_url"])
    ctx.log(f"  marketplace PR opened: {pr.data['html_url']}")


def post_bluesky(ctx: Ctx, p: Post) -> None:
    parts = _parts(p, ctx.variables)
    root: dict | None = None
    parent: dict | None = None
    for i, text in enumerate(parts, 1):
        done = ctx.state.get((ctx.wave, "bluesky", i))
        if ctx.live and done:
            ref = {"uri": done["id"], "cid": done["cid"]}
            root = root or ref
            parent = ref
            ctx.log(f"  bluesky part {i}: already posted, skipping")
            continue
        reply = {"root": root, "parent": parent} if root and parent else None
        if not ctx.live:
            payload = bluesky_payload("<did>", text, reply or ({"<reply to previous part>": True} if i > 1 else None))
            ctx.log(f"  DRY RUN bluesky part {i} -> POST {BLUESKY_PDS}/xrpc/com.atproto.repo.createRecord")
            ctx.log("  " + json.dumps(payload, indent=2, ensure_ascii=False).replace("\n", "\n  "))
            continue
        assert ctx.bsky is not None
        ctx.bsky.login()
        if i > 1 and not (root and parent):
            raise LaunchError("bluesky thread: previous part has no recorded uri/cid")
        payload = bluesky_payload(ctx.bsky.did, text, reply)
        r = ctx.http(
            "POST",
            f"{BLUESKY_PDS}/xrpc/com.atproto.repo.createRecord",
            headers={"Authorization": f"Bearer {ctx.bsky.jwt}"},
            body=payload,
        )
        if r.status != 200:
            raise LaunchError(f"bluesky part {i} failed: HTTP {r.status}")
        ref = {"uri": r.data["uri"], "cid": r.data["cid"]}
        ctx.gh.record(ctx.state_issue, ctx.wave, "bluesky", i, ref["uri"], ref["cid"])
        root = root or ref
        parent = ref
        ctx.log(f"  bluesky part {i} posted: {ref['uri']}")


def post_mastodon(ctx: Ctx, p: Post) -> None:
    parts = _parts(p, ctx.variables)
    base = (ctx.env.get("MASTODON_BASE_URL") or "<MASTODON_BASE_URL>").rstrip("/")
    prev: str | None = None
    for i, text in enumerate(parts, 1):
        done = ctx.state.get((ctx.wave, "mastodon", i))
        if ctx.live and done:
            prev = done["id"]
            ctx.log(f"  mastodon part {i}: already posted, skipping")
            continue
        payload: dict[str, Any] = {"status": text, "visibility": str(p.meta.get("visibility", "public"))}
        if prev:
            payload["in_reply_to_id"] = prev
        elif i > 1:
            payload["in_reply_to_id"] = "<id of previous part>"
        idem = f"launch-w{ctx.wave}-mastodon-{i}-" + hashlib.sha256(text.encode()).hexdigest()[:16]
        if not ctx.live:
            ctx.log(f"  DRY RUN mastodon part {i} -> POST {base}/api/v1/statuses (Idempotency-Key: {idem})")
            ctx.log("  " + json.dumps(payload, indent=2, ensure_ascii=False).replace("\n", "\n  "))
            prev = None
            continue
        if i > 1 and not prev:
            raise LaunchError("mastodon thread: previous part has no recorded id")
        r = ctx.http(
            "POST",
            f"{base}/api/v1/statuses",
            headers={
                "Authorization": f"Bearer {ctx.env['MASTODON_ACCESS_TOKEN']}",
                "Idempotency-Key": idem,
            },
            body=payload,
        )
        if r.status != 200:
            raise LaunchError(f"mastodon part {i} failed: HTTP {r.status}")
        prev = str(r.data["id"])
        ctx.gh.record(ctx.state_issue, ctx.wave, "mastodon", i, prev)
        ctx.log(f"  mastodon part {i} posted: {r.data.get('url', prev)}")


def post_x(ctx: Ctx, p: Post) -> None:
    parts = _parts(p, ctx.variables)
    prev: str | None = None
    for i, text in enumerate(parts, 1):
        done = ctx.state.get((ctx.wave, "x", i))
        if ctx.live and done:
            prev = done["id"]
            ctx.log(f"  x part {i}: already posted, skipping")
            continue
        payload: dict[str, Any] = {"text": text}
        if prev:
            payload["reply"] = {"in_reply_to_tweet_id": prev}
        elif i > 1:
            payload["reply"] = {"in_reply_to_tweet_id": "<id of previous part>"}
        if not ctx.live:
            ctx.log(f"  DRY RUN x part {i} -> POST {X_TWEETS} (OAuth 1.0a user context)")
            ctx.log("  " + json.dumps(payload, indent=2, ensure_ascii=False).replace("\n", "\n  "))
            continue
        if i > 1 and not prev:
            raise LaunchError("x thread: previous part has no recorded id")
        auth = oauth1_header(
            "POST",
            X_TWEETS,
            ctx.env["X_API_KEY"],
            ctx.env["X_API_SECRET"],
            ctx.env["X_ACCESS_TOKEN"],
            ctx.env["X_ACCESS_TOKEN_SECRET"],
        )
        r = ctx.http("POST", X_TWEETS, headers={"Authorization": auth}, body=payload)
        if r.status not in (200, 201):
            raise LaunchError(f"x part {i} failed: HTTP {r.status}")
        prev = str(r.data["data"]["id"])
        ctx.gh.record(ctx.state_issue, ctx.wave, "x", i, prev)
        ctx.log(f"  x part {i} posted: {prev}")


HANDLERS = {
    "discussion": post_discussion,
    "awesome": post_awesome,
    "marketplace": post_marketplace,
    "bluesky": post_bluesky,
    "mastodon": post_mastodon,
    "x": post_x,
}

ORDER = ["discussion", "awesome", "marketplace", "bluesky", "mastodon", "x"]


def build_variables(env: dict) -> dict[str, str]:
    repo = env.get("GITHUB_REPOSITORY", "rubyrayjuntos/hermes-librarian")
    v = {
        "REPO_URL": env.get("LAUNCH_REPO_URL") or f"https://github.com/{repo}",
        "RELEASE_TAG": env.get("RELEASE_TAG") or LAUNCH_TAG,
    }
    sha = env.get("RELEASE_SHA") or ""
    if sha:
        v["RELEASE_SHA"] = sha
    for k, val in env.items():
        if k.startswith("LAUNCH_VAR_") and val:
            v[k[len("LAUNCH_VAR_"):]] = val
    return v


def manual_summary(posts: list[Post], variables: dict[str, str], wave: int) -> str:
    lines = [f"## Manual launch channels, wave {wave} (paste by hand)", ""]
    manual = [p for p in posts if p.channel in MANUAL]
    if not manual:
        lines.append("_No manual-channel files for this wave._")
    for p in manual:
        flag = "enabled" if p.enabled else "disabled (enabled: false)"
        lines += [f"### {p.channel}: {substitute(p.title, variables) or p.path.name}", ""]
        lines.append(f"File `launch/{p.path.name}`, {flag}, scheduled {p.scheduled_utc}.")
        link = p.meta.get("submit_url")
        if link:
            lines.append(f"Submit at: {link}")
        lines.append("")
        for i, t in enumerate(_parts(p, variables), 1):
            if len(p.parts) > 1:
                lines.append(f"**Part {i}**")
                lines.append("")
            lines += ["````text", t, "````", ""]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None, env: dict | None = None, http: Http | None = None,
         out: Callable[[str], None] | None = None) -> int:
    env = dict(os.environ if env is None else env)
    http = http or urllib_http
    out = out or print
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--launch-dir", default="launch")
    ap.add_argument("--validate-only", action="store_true",
                    help="validate every wave's enabled posts and exit (no network)")
    args = ap.parse_args(argv)

    try:
        posts = load_dir(Path(args.launch_dir))
    except LaunchError as e:
        out(f"::error::{e}")
        return 2
    variables = build_variables(env)

    if args.validate_only:
        errs = validate(posts, variables)
        for e in errs:
            out(f"::error::{e}")
        out(f"validated {len(posts)} launch files, {sum(p.enabled for p in posts)} enabled, {len(errs)} errors")
        return 1 if errs else 0

    event = env.get("GITHUB_EVENT_NAME", "workflow_dispatch")
    now = env.get("LAUNCH_NOW_UTC") or dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        wave = resolve_wave(event, env.get("INPUT_WAVE"), now, env.get("RELEASE_TAG"))
    except LaunchError as e:
        out(f"::error::{e}")
        return 2
    if wave is None:
        out(f"event {event} (now {now}, tag {env.get('RELEASE_TAG', '')}) does not match a launch wave; nothing to do")
        return 0

    live = is_live(event, env.get("INPUT_DRY_RUN"), env.get("LAUNCH_LIVE"))
    mode = "LIVE" if live else "DRY RUN"
    out(f"launch wave {wave}: {mode} (event={event}, LAUNCH_LIVE={'true' if env.get('LAUNCH_LIVE') == 'true' else 'not true'})")

    wave_posts = [p for p in posts if p.wave == wave]
    errs = validate(wave_posts, variables)
    if errs:
        for e in errs:
            out(f"::error::{e}")
        out(f"validation failed with {len(errs)} error(s); nothing was posted")
        return 1

    enabled = [p for p in wave_posts if p.enabled and p.channel in AUTOMATED]
    for p in wave_posts:
        if not p.enabled:
            out(f"  skip {p.path.name} ({p.channel}): enabled: false")

    gh = GitHub(http, env.get("GITHUB_TOKEN", ""), env.get("GITHUB_REPOSITORY", "rubyrayjuntos/hermes-librarian"))
    state_issue: int | None = None
    state: dict = {}
    if live:
        missing = _need(env, *required_secrets(enabled))
        if missing:
            out(f"::error::missing secrets/env for live posting: {', '.join(missing)}; nothing was posted")
            return 1
        try:
            state_issue, state = gh.load_state(create=True)
        except LaunchError as e:
            out(f"::error::{e}")
            return 1
    elif env.get("GITHUB_TOKEN"):
        try:
            state_issue, state = gh.load_state(create=False)
            out(f"  state issue: {state_issue if state_issue else 'none yet'}; {len(state)} recorded part(s)")
        except LaunchError as e:
            out(f"  note: could not read state issue ({e}); dry run continues")

    ctx = Ctx(env, http, gh, live, wave, variables, state_issue, state, out, [], BlueskySession(http, env))
    rc = 0
    for chan in ORDER:
        for p in [q for q in enabled if q.channel == chan]:
            out(f"channel {chan} ({p.path.name}, scheduled {p.scheduled_utc}):")
            try:
                HANDLERS[chan](ctx, p)
            except LaunchError as e:
                out(f"::error::{chan}: {e}")
                rc = 1
                break
        if rc:
            break

    summary = manual_summary(wave_posts, variables, wave)
    sp = env.get("GITHUB_STEP_SUMMARY")
    if sp:
        with open(sp, "a", encoding="utf-8") as f:
            f.write(f"# Launch wave {wave}: {mode}\n\n" + summary)
    out(summary)
    return rc


if __name__ == "__main__":
    sys.exit(main())
