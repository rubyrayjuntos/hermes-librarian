"""Quantity aggregate routing, rendering and aggregate-time helpers.

CAP-031 Parts 1-2 (#334, HM-00B B-24): identical bodies/constants to
hermes_librarian/quantities.py for the pure routing/render subset
(classify_aggregate, AggregateQuery/AggregateResult,
format_aggregate_line, attach_aggregate) and the aggregate-time read
helpers (restatement collapse, row selection, inflection matching,
event-date resolution, latest-state supersession, date_diff value),
running on the extracted core normalize_surface (._entities). The
legacy comparator remains unchanged. Quantity extraction/write path,
provider orchestration (_aquantity_line), config binding
(quantity_aggregate/routes/question_routing) and prefetch wiring stay
legacy until their slices. Private service, not a new public API.
"""
from __future__ import annotations

import html
import re
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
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


# --- CAP-031 Part 2: aggregate-time helpers (identical bodies) ----------------

_NUM = r"(?:\d+(?:\.\d+)?|" + "|".join(WORD_NUMBERS) + r")"


_MONTHS = {m: i for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july", "august",
     "september", "october", "november", "december"], start=1)}


_MONTH_ABBR = {m[:3]: i for m, i in _MONTHS.items()}


MINUTES_PER = {"minute": Decimal(1), "hour": Decimal(60), "day": Decimal(1440), "week": Decimal(10080)}


_SENTENCE_RE = re.compile(r"[^.!?\n]+(?:[.!?]+|$)")


_DECIMAL_DOT = re.compile(r"(?<=\d)\.(?=\d)")


_WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


_LAST_WEEKDAY = re.compile(r"\blast\s+(?P<wd>" + "|".join(_WEEKDAYS) + r")\b", re.IGNORECASE)


_ISO_DATE = re.compile(r"\b(?P<y>\d{4})-(?P<m>\d{2})-(?P<d>\d{2})\b")


_MONTH_DATE = re.compile(
    r"\b(?P<mon>january|february|march|april|may|june|july|august|september|october|november|december"
    r"|jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec)\.?\s+(?P<d>\d{1,2})(?:st|nd|rd|th)?"
    r"(?:,?\s+(?P<y>\d{4}))?\b", re.IGNORECASE)


_DAYS_AGO = re.compile(rf"\b(?P<n>{_NUM})\s+(?P<u>days?|weeks?)\s+ago\b", re.IGNORECASE)


_YESTERDAY = re.compile(r"\byesterday\b", re.IGNORECASE)


_TODAY = re.compile(r"\btoday\b", re.IGNORECASE)


def _to_decimal(raw: str) -> Optional[Decimal]:
    raw = (raw or "").strip().lower().replace(",", "")
    if raw in WORD_NUMBERS:
        return Decimal(WORD_NUMBERS[raw])
    try:
        return Decimal(raw)
    except (InvalidOperation, ValueError):
        return None


def _sentences(text: str) -> list[tuple[int, str]]:
    masked = _DECIMAL_DOT.sub("\x00", text)
    out = []
    for m in _SENTENCE_RE.finditer(masked):
        if m.group(0).strip():
            out.append((m.start(), text[m.start():m.end()]))
    return out


def _content_tokens(text: str) -> list[str]:
    toks = []
    for tok in normalize_surface(text).split():
        if tok in _STOP or tok in WORD_NUMBERS or tok in _MONTHS or tok in _MONTH_ABBR:
            continue
        if any(ch.isdigit() for ch in tok) or len(tok) < 2:
            continue
        toks.append(tok)
    return toks


def _resolve_date(sentence: str, anchor: Optional[datetime]) -> Optional[date]:
    m = _ISO_DATE.search(sentence)
    if m:
        try:
            return date(int(m["y"]), int(m["m"]), int(m["d"]))
        except ValueError:
            return None
    m = _MONTH_DATE.search(sentence)
    if m:
        mon_raw = m["mon"].lower()
        month = _MONTHS.get(mon_raw) or _MONTH_ABBR.get(mon_raw[:3])
        if mon_raw == "may" and m["y"] is None:
            month = None  # "may 3" is too often the modal verb; it needs a year
        year = int(m["y"]) if m["y"] else (anchor.year if anchor is not None else None)
        if month and year:
            try:
                return date(year, month, int(m["d"]))
            except ValueError:
                return None
    if anchor is None:
        return None
    base = anchor.date()
    m = _DAYS_AGO.search(sentence)
    if m:
        n = _to_decimal(m["n"])
        if n is not None and n == n.to_integral_value():
            days = int(n) * (7 if m["u"].lower().startswith("week") else 1)
            return base - timedelta(days=days)
    if _YESTERDAY.search(sentence):
        return base - timedelta(days=1)
    m = _LAST_WEEKDAY.search(sentence)
    if m:
        back = (base.weekday() - _WEEKDAYS.index(m["wd"].lower())) % 7 or 7
        return base - timedelta(days=back)
    if _TODAY.search(sentence):
        return base
    return None


def _measure(row: dict) -> Optional[Decimal]:
    return row.get("count_value") if row.get("unit") == "count" else row.get("amount")


def _same_item(a: str, b: str) -> bool:
    ta, tb = set((a or "").split()), set((b or "").split())
    if not ta or not tb:
        return False
    return len(ta & tb) / min(len(ta), len(tb)) >= 0.5


def _stated_order(row: dict) -> tuple:
    t = row.get("event_time") or datetime.min.replace(tzinfo=timezone.utc)
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    d = row.get("event_date") or t.date()
    return (d, t, row.get("span_id") or 0)


def collapse_restatements(rows: list[dict]) -> list[dict]:
    """The rows that are separate events, from the rows one aggregate matched. Pure.

    1. Running totals ("six times now", "so far", "a total of"): the latest running total of a
       unit replaces every earlier row of that unit; later plain events still add to it.
    2. Restatements: a row with the same unit, the same value and the same item (half of the
       smaller item's tokens shared) as a kept row is the same event when either row carries a
       recap cue ("recently", "like I said") or both carry the same explicit event_date.
    Two plain mentions with no date ("I spent $15 on coffee." twice) stay two events.
    """
    ordered = sorted(rows, key=lambda r: (r.get("event_time") or datetime.min, r.get("span_id") or 0))
    latest_total: dict[Optional[str], dict] = {}
    for r in sorted(ordered, key=_stated_order):  # Sprint 4b: the stated date first, then the session time
        if r.get("mention") == "running_total":
            latest_total[r.get("unit")] = r
    survivors = []
    for r in ordered:
        total = latest_total.get(r.get("unit"))
        if total is not None and r is not total:
            if r.get("mention") == "running_total" or _stated_order(r) <= _stated_order(total):
                continue
            if _measure(r) == _measure(total) and _same_item(r.get("item_canon", ""), total.get("item_canon", "")):
                continue  # "we've met up twice before" restates "twice already"
        survivors.append(r)
    kept: list[dict] = []
    # Per (unit, value) bucket: every kept row, kept recaps, and kept rows by explicit date. A plain
    # undated row can only restate a kept recap, so it is checked against recaps only.
    buckets: dict[tuple, tuple[list[dict], list[dict], dict]] = {}
    for r in survivors:
        rows_b, recaps_b, by_date_b = buckets.setdefault((r.get("unit"), _measure(r)), ([], [], {}))
        if r.get("mention") == "recap":
            pool = rows_b
        else:
            pool = recaps_b + by_date_b.get(r.get("event_date"), []) if r.get("event_date") else recaps_b
        item = r.get("item_canon", "")
        if any(_same_item(k.get("item_canon", ""), item) for k in pool):
            continue
        kept.append(r)
        rows_b.append(r)
        if r.get("mention") == "recap":
            recaps_b.append(r)
        if r.get("event_date") is not None:
            by_date_b.setdefault(r.get("event_date"), []).append(r)
    return kept


def stem(tok: str) -> str:
    return tok[:-1] if len(tok) > 3 and tok.endswith("s") and not tok.endswith("ss") else tok


_ROW_WORD = re.compile(r"[a-z0-9]+")


_VOWELS = "aeiou"


def inflections(word: str) -> tuple[str, ...]:
    """The regular verb and noun forms of one word ('raise' -> raises, raised, raising). Matching only."""
    w = (word or "").lower()
    if len(w) < 3 or not w.isalpha():
        return (w,) if w else ()
    out = [w, w + "s"]
    if w.endswith(("s", "x", "z", "ch", "sh")):
        out.append(w + "es")
    if w.endswith("e"):
        out += [w + "d", w[:-1] + "ing"]
    elif w.endswith("y") and w[-2] not in _VOWELS:
        out += [w[:-1] + "ies", w[:-1] + "ied", w + "ing"]
    else:
        out += [w + "ed", w + "ing"]
        if len(w) >= 3 and w[-1] not in _VOWELS + "wxy" and w[-2] in _VOWELS and w[-3] not in _VOWELS:
            out += [w + w[-1] + "ed", w + w[-1] + "ing"]  # run -> running
    return tuple(dict.fromkeys(out))


def candidate_tokens(query: AggregateQuery) -> list[str]:
    """Tokens for the candidate SQL: the question's tokens plus the inflections of a one-word item."""
    out = list(query.item_tokens)
    for items, _context in query.groups:
        if len(items) == 1:
            for form in inflections(stem(items[0])):
                if form not in out:
                    out.append(form)
    return out


def _group_hit(row: dict, items: set[str], context: set[str]) -> bool:
    """A row is about one named item when its item words or its summary hold at least two of that
    item's words (one, for a one-word item). Context words ("for Rex", "at the market") never count.
    A one-word item also matches its inflected forms ("raise" meets "raised"); a longer item keeps
    exact forms, because inflecting every item added wrong totals (Sprint 4b follow-up)."""
    words = {stem(t) for t in (row.get("item_canon") or "").split()}
    words |= {stem(t) for t in _ROW_WORD.findall((row.get("summary") or "").lower())}
    if len(items) == 1:
        (item,) = items
        forms = set(inflections(item))
        return bool(words & forms) or any(item in inflections(w) for w in words)
    hit = words & items
    if not hit:
        return False
    return len(hit) >= min(2, len(items))


def select_rows(query: AggregateQuery, rows: list[dict]) -> list[dict]:
    """The separate events one count / sum answers from, or [] to inject nothing (Sprint 4b). Pure.

    Keeps rows that name one of the question's items, collapses restatements, then abstains when a
    named item has no row (a partial total is a wrong total) or when a total over several things
    rests on one row.
    """
    groups = query.groups or ((tuple(query.item_tokens), ()),)
    sets = [({stem(t) for t in items}, {stem(t) for t in context}) for items, context in groups]
    matched = [r for r in rows if any(_group_hit(r, i, c) for i, c in sets)]
    kept = collapse_restatements(matched)
    if not kept:
        return []
    if any(not any(_group_hit(r, i, c) for r in kept) for i, c in sets):
        return []
    if query.multi and len(sets) == 1 and len(kept) == 1:
        return []
    return kept


_ABBR_END = re.compile(r"\b(?:st|mt|ft|dr|mr|mrs|ms|jr|sr)\.\s*$", re.IGNORECASE)


def _event_sentences(text: str) -> list[str]:
    """Sentences for the date_diff event turn, with "St." / "Dr."-style abbreviations kept inside
    their sentence (spec decision 28), so "the mass at St. Mary's on January 2nd" keeps its date.
    Only this read path uses it; extraction sentences are unchanged."""
    out: list[str] = []
    for _off, sentence in _sentences(text):
        if out and _ABBR_END.search(out[-1]):
            out[-1] = out[-1] + sentence
        else:
            out.append(sentence)
    return out


def event_date_from_turn(text: str, item_tokens, *, anchor: datetime) -> date:
    """The date one turn gives for an event: a date phrase in the sentence that names the event
    ("on February 26th", "yesterday", "3 days ago", "last Tuesday"), else the turn's own date."""
    wanted = set(item_tokens or ())
    scored = []
    for i, sentence in enumerate(_event_sentences(text or "")):
        score = len(wanted & set(_content_tokens(sentence)))
        if score:
            scored.append((-score, i, sentence))
    # The best-scoring sentence that names the event and carries a date phrase (spec decision 28);
    # the turn's own date only when no sentence naming the event has one.
    for _neg, _i, sentence in sorted(scored):
        resolved = _resolve_date(sentence, anchor)
        if resolved is not None:
            return resolved
    return anchor.date()


_LATER_NUM = r"(?:\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?|" + "|".join(WORD_NUMBERS) + r")"


_ANY_NUM = re.compile(r"\b(?:" + "|".join(w for w in WORD_NUMBERS if w != "one") + r")\b|\d", re.IGNORECASE)


def _later_value(raw: str) -> Optional[Decimal]:
    return _to_decimal(raw.replace(",", ""))


def newer_state_value(subject: str, value: Decimal, later_turns) -> tuple[str, Optional[Decimal], Optional[int]]:
    """Does a later user turn restate the subject's count? (decision, value, index of that turn).

    later_turns: contents of the owner's user turns after the claim's turn, newest first. The newest
    turn whose sentence names the subject's head noun next to a number decides:
    - one number written right before the noun ("four bikes", "1,300 Instagram followers") is the
      newer value: "replace" when it differs from the claim, "keep" when it is the same;
    - any other number in that sentence, or two different values, holds the latest back ("abstain").
    No later sentence with the noun and a number: "keep". Text is read in memory only.
    """
    words = [t for t in normalize_surface(subject or "").split() if t]
    if not words:
        return ("keep", value, None)
    variants = token_variants([words[-1]])
    noun = "|".join(re.escape(v) for v in sorted(variants, key=len, reverse=True))
    noun_re = re.compile(r"\b(?:" + noun + r")\b", re.IGNORECASE)
    attached_re = re.compile(r"(?<![\w.])(?P<n>" + _LATER_NUM + r")\s+(?:[a-z][a-z\-]*\s+)?(?:" + noun + r")\b",
                             re.IGNORECASE)
    for idx, text in enumerate(later_turns or ()):
        found: set[Decimal] = set()
        ambiguous = False
        for _, sentence in _sentences(text or ""):
            if not noun_re.search(sentence) or not _ANY_NUM.search(sentence):
                continue
            attached = [m for m in attached_re.finditer(sentence)]
            rest = attached_re.sub(" ", sentence)
            if _ANY_NUM.search(rest):
                ambiguous = True
            for m in attached:
                v = _later_value(m["n"])
                if v is None:
                    ambiguous = True
                else:
                    found.add(v)
        if not found and not ambiguous:
            continue
        if ambiguous or len(found) != 1:
            return ("abstain", None, None)
        newer = next(iter(found))
        if newer == value:
            return ("keep", value, None)
        return ("replace", newer, idx)
    return ("keep", value, None)


def date_diff_value(d1: date, d2: date, target: str, *, same_turn: bool = False) -> tuple[Optional[Decimal], str]:
    """Days (or whole weeks, rounded half up) between two event dates (spec decision 28).

    Two named events found on one turn, or on the same day, are not a measured gap: the value is
    None (hold back). A gap asked in weeks is reported in whole weeks; the caller holds back 0.
    """
    unit = "week" if target == "week" else "day"
    days = abs((d2 - d1).days)
    if same_turn or days == 0:
        return (None, unit)
    if unit == "week":
        return ((Decimal(days) / Decimal(7)).quantize(Decimal(1), rounding=ROUND_HALF_UP), unit)
    return (Decimal(days), unit)


STATE_MEASURE_VERBS = frozenset({"amount_is", "count_is"})


def parse_state_measure(verb: str, surface: str) -> tuple[Optional[Decimal], Optional[str], Optional[str]]:
    """Typed copy of a state quantity's literal: (amount, unit, currency), or all None."""
    raw = (surface or "").strip()
    if verb == "amount_is":
        m = re.fullmatch(r"(-)?\$\s?(\d{1,3}(?:,\d{3})+|\d+)(\.\d{1,2})?", raw)
        if not m:
            return None, None, None
        val = _to_decimal((m.group(2) or "") + (m.group(3) or ""))
        if val is None:
            return None, None, None
        return (-val if m.group(1) else val), "usd", "USD"
    if verb == "count_is":
        val = _to_decimal(raw)
        if val is None:
            return None, None, None
        return val, "count", None
    return None, None, None

