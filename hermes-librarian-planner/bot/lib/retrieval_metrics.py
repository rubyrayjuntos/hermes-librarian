"""Deterministic, zero-model retrieval metrics for the Tier 1 funnel."""
from __future__ import annotations

import math
import re
from typing import Any

NOT_MEASURED = "not_measured"
SPAN_RE = re.compile(r'<span[^>]*\bid="(\d+)"[^>]*>(.*?)</span>', re.DOTALL)
TAG_RE = re.compile(r"<[^>]+>")


def _normalized(value: str) -> str:
    return " ".join(TAG_RE.sub(" ", value).lower().split())


def _answer_strings(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [item for child in value for item in _answer_strings(child)]
    if isinstance(value, dict):
        return [item for child in value.values() for item in _answer_strings(child)]
    return []


def _gold_turns(question: dict[str, Any]) -> list[tuple[str, str]]:
    return [
        (str(session_id), _normalized(str(turn.get("content") or "")))
        for session_id, session in zip(
            question.get("haystack_session_ids") or [],
            question.get("haystack_sessions") or [],
        )
        for turn in session
        if turn.get("has_answer")
    ]


def score_retrieval(
    question: dict[str, Any], rendered: str, rows: list[Any], owner: str, *, k: int = 8
) -> dict[str, Any]:
    """Score rendered evidence order against LongMemEval answer-bearing turns."""
    snippets: dict[int, str] = {}
    ordered_ids: list[int] = []
    for match in SPAN_RE.finditer(rendered):
        turn_id = int(match.group(1))
        if turn_id not in snippets:
            ordered_ids.append(turn_id)
            snippets[turn_id] = _normalized(match.group(2))
    by_id = {int(row["id"]): row for row in rows if row["agent_identity"] == owner}
    gold = set(_gold_turns(question))
    ranked = []
    for turn_id in ordered_ids[:k]:
        row = by_id.get(turn_id)
        if row is None:
            ranked.append(False)
            continue
        session = str(row["session_id"] or "").split(":", 1)[-1]
        ranked.append((session, _normalized(str(row["content"] or ""))) in gold)
    relevant = sum(ranked)
    recall = relevant / len(gold) if gold else NOT_MEASURED
    reciprocal_rank = next((1.0 / rank for rank, hit in enumerate(ranked, 1) if hit), 0.0)
    dcg = sum(1.0 / math.log2(rank + 1) for rank, hit in enumerate(ranked, 1) if hit)
    ideal_hits = min(len(gold), k)
    ideal = sum(1.0 / math.log2(rank + 1) for rank in range(1, ideal_hits + 1))
    ndcg = dcg / ideal if ideal else NOT_MEASURED

    answers = [_normalized(value) for value in _answer_strings(question.get("answer"))]
    answers = [value for value in answers if value]
    matchable = {
        answer
        for answer in answers
        if any(answer in gold_content for _, gold_content in gold)
    }
    window_hit: bool | str
    if not matchable:
        window_hit = NOT_MEASURED
    else:
        relevant_snippets = [
            snippets[turn_id]
            for turn_id, hit in zip(ordered_ids[:k], ranked)
            if hit and turn_id in snippets
        ]
        window_hit = any(answer in snippet for answer in matchable for snippet in relevant_snippets)
    return {
        "k": k,
        "gold_turns": len(gold),
        "retrieved_turns": len(ranked),
        "recall_at_k": recall,
        "ndcg_at_k": ndcg,
        "mrr": reciprocal_rank,
        "window_hit": window_hit,
        "window_hit_basis": "exact normalized frozen-answer substring",
    }


def summarize_scores(rows: list[dict[str, Any]]) -> dict[str, Any]:
    def mean(key: str) -> float | str:
        values = [float(row[key]) for row in rows if isinstance(row.get(key), (int, float))]
        return sum(values) / len(values) if values else NOT_MEASURED

    measurable_windows = [row["window_hit"] for row in rows if isinstance(row.get("window_hit"), bool)]
    return {
        "questions": len(rows),
        "mean_recall_at_k": mean("recall_at_k"),
        "mean_ndcg_at_k": mean("ndcg_at_k"),
        "mean_mrr": mean("mrr"),
        "window_hit_rate": (
            sum(measurable_windows) / len(measurable_windows)
            if measurable_windows
            else NOT_MEASURED
        ),
        "window_hit_measurable_questions": len(measurable_windows),
    }
