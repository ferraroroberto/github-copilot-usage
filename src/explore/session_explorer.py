"""Session explorer: the period's sessions, optionally narrowed to one model and ordered by what it billed.

A model is picked and counted the way the request explorer does it: by its group key, so every
spelling and alias of one model counts together, and a bookmarked raw label or old key resolves
to today's group. The option counts are sessions, which is how many rows picking one would show.

The session rows themselves come from ``aggregate.get_sessions`` (or from the read model, passed
in as ``rows``), so a filtered row keeps its whole-session figures and adds ``model_use``, the
chosen model's share of them. That share is read from the same records both paths hold.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from src.analysis import aggregate
from src.explore import request_explorer
from src.sources.vscode_parser import RequestRecord


def explore(
    records: List[RequestRecord], period: str = "all", model: str = "", rows: Optional[List[dict]] = None,
) -> Dict[str, Any]:
    """The period's session rows, the model options and the resolved model (empty: every model)."""
    labels = aggregate.labels_for(records)
    selected = labels.key(model) if model else ""

    # (ide, session id) -> model key -> that model's share of the session.
    use: Dict[Tuple[str, str], Dict[str, Dict[str, Any]]] = {}
    names: Dict[str, str] = {}
    for r in aggregate.records_in_period(records, period):
        key = labels.key(r.model)
        names.setdefault(key, labels.label(r.model))
        share = use.setdefault((r.ide, r.session_id), {}).setdefault(
            key, {"requests": 0, "billed_requests": 0, "credits": 0.0},
        )
        share["requests"] += 1
        if r.credits is not None:
            share["billed_requests"] += 1
            share["credits"] += r.credits

    counts: Dict[str, int] = {}
    for shares in use.values():
        for key in shares:
            counts[key] = counts.get(key, 0) + 1
    # A selected model stays listed when the period has no session that used it.
    if selected and selected not in counts:
        counts[selected] = 0
        names[selected] = labels.label(selected)

    sessions = aggregate.get_sessions(records, period, rows)
    if selected:
        matched: List[dict] = []
        for row in sessions:
            share = use.get((row["ide"], row["session_id"]), {}).get(selected)
            if share is not None:
                matched.append({**row, "model_use": {**share, "credits": round(share["credits"], 4)}})
        matched.sort(key=lambda x: (x["model_use"]["credits"], x["last_ts"]), reverse=True)
        sessions = matched

    return {
        "period": period,
        "model": selected,
        "models": request_explorer.option_list(counts, names),
        "sessions": sessions,
    }
