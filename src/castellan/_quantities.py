"""Quantity aggregate routing and rendering extracted from the unchanged legacy module.

CAP-031 Part 1 (#334, HM-00B B-24): identical bodies/constants to
hermes_librarian/quantities.py for the pure routing/render subset
(classify_aggregate, AggregateQuery/AggregateResult,
format_aggregate_line, attach_aggregate and their pure dependencies),
running on the extracted core normalize_surface (._entities). The
legacy comparator remains unchanged. Quantity extraction, aggregate
store reads, provider orchestration (_aquantity_line), config binding
(quantity_aggregate/routes/question_routing) and prefetch wiring stay
legacy until their slices. Private service, not a new public API.
"""
from __future__ import annotations

import html
import re
from dataclasses import dataclass, field, replace
from decimal import Decimal
from typing import Optional

from ._entities import normalize_surface

MAX_RENDERED_SPANS = 20

WORD_NUMBERS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
}
UNIT_OF = {
    "hour": "hour", "hours": "hour", "hr": "hour", "hrs": "hour",
    "minute": "minute", "minutes": "minute", "min": "minute", "mins": "minute",
    "day": "day", "days": "day", "week": "week", "weeks": "week",
}

_STOP = frozenset("""
a an the of to in on for and or but so as at by with from into onto over under about around than then
too very really just also still even only lately recently now today yesterday tonight tomorrow ago
i me my mine myself we us our ours you your yours he him his she her hers they them their theirs it its
this that these those there here which who whom whose what when where why how while
is are was were be been being am have has had having do does did done doing will would could should
can may might must shall get got gets getting spent spend spends spending paid pay pays paying cost
costs costing took take takes taking totally total worth each every per some any all both
week weeks day days hour hours minute minutes min mins hr hrs month months year years time times
usd dollars dollar bucks once twice thrice x around roughly nearly almost
new last first next other another one more most much many lot lots
later earlier afterwards finally eventually again
remember think know guess believe like actually basically honestly pretty costed totaling totalling
totaled totalled exact exactly
""".split())

_Q_STOP = _STOP | frozenset("""
how many much often long number amount money total combined altogether overall sum all whole
did do does have has had am is are was were i my me in on of the a an for to with since this past
currently current latest now these days moment right far so ever spend spent spending cost
between passed after before apart take took it
""".split())
_DATE_DIFF_RE = re.compile(
    r"\bhow many (?:days|weeks|months)\b.*\b(?:between|after|before|since|passed|apart|until)\b"
    r"|\bhow long (?:after|before|between|since|did it take)\b", re.IGNORECASE)
_LATEST_RE = re.compile(r"\b(?:currently|right now|now|these days|latest|at the moment|at present)\b",
                        re.IGNORECASE)
_LATEST_OPENER = re.compile(r"\b(?:how many|how much|what(?:'s| is| was) my|what are my)\b", re.IGNORECASE)
# Precision tuning from the Sprint 4 ablation (spec 3.4: "tune only by the ablation"). Comparisons,
# rates, relative dates and "most recent" are not sums; distinct-thing counts ("how many plants")
# are not event counts. Those stay on today's vector path.
_NOT_AGGREGATE_Q = re.compile(
    r"\b(?:more|less|fewer|difference|compared?|cheaper|save|saved|saving|savings|discount|each|apiece"
    r"|per|average|typical|typically|usually|ago|most recent|last time|first time|percent|percentage"
    r"|when|years|months|a (?:day|week|month|year)|exceed|exceeded)\b",
    re.IGNORECASE)
_TOTAL_CUE = re.compile(r"\b(?:total|in total|altogether|combined|in all|all together)\b", re.IGNORECASE)
_HOW_LONG = re.compile(r"\bhow (?:long|much time)\b", re.IGNORECASE)
_DURATION_Q = re.compile(r"\b(?:how many|number of) (hours|minutes|days|weeks)\b", re.IGNORECASE)
# Sprint 4b: the named items of a count / sum question, split on "," and "and"; a trailing "for X" /
# "at X" phrase is context (who it was for, where), not the thing asked about.
_GROUP_SPLIT = re.compile(r"[,;&]|\band\b", re.IGNORECASE)
_CONTEXT_PREP = re.compile(r"\b(?:for|at)\b", re.IGNORECASE)
_GENERIC_ITEM = frozenset("old recent purchased bought main little big few several whole entire latest".split())
_MULTI_CUE = re.compile(r"\b(?:total|altogether|combined|in all|all together|all (?:the|my|of)|across)\b",
                        re.IGNORECASE)
_MONEY_SUM_Q = re.compile(r"\b(?:how much|total)\b", re.IGNORECASE)
_COUNT_Q_RE = re.compile(r"\b(?:how many|number of) times\b", re.IGNORECASE)
_MONEY_Q = re.compile(r"\b(?:money|spend|spent|cost|costs|pay|paid|raise|raised|price|dollars?|earn|earned"
                      r"|budget|salary|expenses?|bucks|save|saved)\b|\$", re.IGNORECASE)
_UNIT_Q = re.compile(r"\b(hours?|minutes?|days?|weeks?)\b", re.IGNORECASE)
_BETWEEN = re.compile(r"\bbetween\s+(?P<a>.+?)\s+and\s+(?P<b>.+?)(?:\?|$)", re.IGNORECASE)


@dataclass(frozen=True)
class AggregateQuery:
    route: str  # count | sum | date_diff | latest | lookup
    item_tokens: tuple[str, ...] = ()
    unit_class: Optional[str] = None  # count | money | duration | date
    target_unit: Optional[str] = None  # hour | minute | day | week
    items: tuple[tuple[str, ...], ...] = field(default_factory=tuple)
    item: str = ""  # the question's item words, for the rendered line
    item_phrases: tuple[str, ...] = ()  # date_diff: the two event phrases, embedded to find their turns
    # count / sum (Sprint 4b): ((item tokens, context tokens), ...) per named item, and whether the
    # question asks for a total over several things ("in total", "combined", "across all").
    groups: tuple[tuple[tuple[str, ...], tuple[str, ...]], ...] = ()
    multi: bool = False


@dataclass(frozen=True)
class AggregateResult:
    route: str
    item: str
    value: Optional[Decimal]
    unit: Optional[str]
    rows: int
    span_ids: tuple[int, ...] = ()


def token_variants(tokens: list[str]) -> tuple[str, ...]:
    """Each token plus a naive singular/plural twin, so 'games' meets 'game'."""
    out: list[str] = []
    for tok in tokens:
        singular = tok[:-1] if len(tok) > 3 and tok.endswith("s") and not tok.endswith("ss") else None
        plural = tok + "s" if not tok.endswith("s") else None
        for v in (tok, singular, plural):
            if v and v not in out:
                out.append(v)
    return tuple(out)


def _q_tokens(text: str) -> list[str]:
    return [t for t in normalize_surface(text).split()
            if t not in _Q_STOP and not t.isdigit() and t not in WORD_NUMBERS and t not in UNIT_OF
            and len(t) > 1]


def _event_phrase(part: str) -> str:
    """'the day I repotted the fern' -> 'I repotted the fern' (bounded; embedded, never stored)."""
    p = re.sub(r"^\s*(?:the\s+(?:day|time|date|week|night|morning|evening)\s+(?:when\s+|that\s+)?)", "",
               part.strip(), flags=re.IGNORECASE)
    return p.strip(" ?.!,'\"")[:200]


def _item_groups(question: str) -> tuple[tuple[tuple[str, ...], tuple[str, ...]], ...]:
    out: list[tuple[tuple[str, ...], tuple[str, ...]]] = []
    for part in _GROUP_SPLIT.split(question):
        m = _CONTEXT_PREP.search(part)
        head, ctx = (part[:m.start()], part[m.end():]) if m else (part, "")
        items = tuple(t for t in _q_tokens(head) if t not in _GENERIC_ITEM)
        context = tuple(t for t in _q_tokens(ctx) if t not in _GENERIC_ITEM)
        if items:
            out.append((items, context))
        elif context and out:
            out[-1] = (out[-1][0], out[-1][1] + context)
    return tuple(out)


def _counted(query: AggregateQuery, question: str) -> AggregateQuery:
    return replace(query, groups=_item_groups(question), multi=bool(_MULTI_CUE.search(question)))


def classify_aggregate(question: str) -> AggregateQuery:
    """Keyword router, not a model. Unknown shapes are 'lookup' (today's vector path)."""
    q = (question or "").strip()
    if not q:
        return AggregateQuery("lookup")
    unit_m = _UNIT_Q.search(q)
    target = UNIT_OF.get(unit_m.group(1).lower()) if unit_m else None
    words = _q_tokens(q)
    tokens = token_variants(words)
    item = " ".join(words)
    if re.search(r"\bhow many (?:months|years)\b", q, re.IGNORECASE):
        return AggregateQuery("lookup")  # no month/year unit in the closed list
    if _DATE_DIFF_RE.search(q):
        m = _BETWEEN.search(q)
        if not m:
            return AggregateQuery("lookup")
        items = tuple(token_variants(_q_tokens(part)) for part in (m["a"], m["b"]))
        if not all(items):
            return AggregateQuery("lookup")
        phrases = tuple(_event_phrase(part) for part in (m["a"], m["b"]))
        return AggregateQuery("date_diff", tokens, "date", target or "day", items, item, phrases)
    if _NOT_AGGREGATE_Q.search(q):
        return AggregateQuery("lookup")
    if _LATEST_RE.search(q) and _LATEST_OPENER.search(q):
        unit_class = "money" if _MONEY_Q.search(q) and "how many" not in q.lower() else "count"
        return AggregateQuery("latest", tokens, unit_class, item=item)
    duration = _DURATION_Q.search(q)
    if duration:
        return _counted(AggregateQuery("sum", tokens, "duration", UNIT_OF[duration.group(1).lower()], item=item), q)
    if _HOW_LONG.search(q):
        if _TOTAL_CUE.search(q):
            return _counted(AggregateQuery("sum", tokens, "duration", None, item=item), q)
        return AggregateQuery("lookup")
    if _COUNT_Q_RE.search(q):
        return _counted(AggregateQuery("count", tokens, "count", item=item), q)
    if _MONEY_Q.search(q) and _MONEY_SUM_Q.search(q):
        return _counted(AggregateQuery("sum", tokens, "money", item=item), q)
    return AggregateQuery("lookup")



def _fmt_decimal(value: Decimal) -> str:
    if value == value.to_integral_value():
        return str(value.quantize(Decimal(1)))
    return format(value.normalize(), "f")


def format_aggregate_line(result: AggregateResult) -> str:
    """One aggregate line. An empty result says so; it never renders a zero it did not sum."""
    item = html.escape(result.item or "", quote=True)
    unit = html.escape(result.unit or "", quote=True)
    if result.value is None or result.rows == 0:
        return (f'<aggregate op="{result.route}" item="{item}" value="none" unit="{unit}" rows="0" '
                f'note="no stored quantity"/>')
    spans = ",".join(str(int(s)) for s in result.span_ids[:MAX_RENDERED_SPANS])
    return (f'<aggregate op="{result.route}" item="{item}" value="{_fmt_decimal(result.value)}" '
            f'unit="{unit}" rows="{int(result.rows)}" spans="{spans}"/>')


def attach_aggregate(block: str, line: str) -> str:
    """Put the aggregate line first inside the memory block (or a bare block when no excerpts)."""
    if not line:
        return block
    if not (block or "").strip():
        return f"<memory>\n  {line}\n</memory>\n"
    if block.startswith("<memory>\n"):
        return block.replace("<memory>\n", f"<memory>\n  {line}\n", 1)
    return f"{line}\n{block}"
