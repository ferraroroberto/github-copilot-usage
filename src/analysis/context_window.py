"""Context %: how full the model's context window was on a request.

``context % = 100 * prompt tokens of one model call (cached included) / model window``. The
definition and the window table are shared with other tools that track the same measure, so
they live here and in ``docs/context-usage.md`` and nowhere else; a test holds the two equal.

A model with no known window, or a request with no single-call prompt figure, is unknown
(``None``), never 0. Nothing here imports the rest of the app's analysis.
"""

from __future__ import annotations

import re
from statistics import median
from typing import Any, Dict, Iterable, Optional

from src.analysis.model_labels import normalize
from src.sources.vscode_parser import RequestRecord

# Normalised model name (``model_labels.normalize``) -> the vendor's published window in tokens.
# Exact names only: a model never inherits a sibling's window. Sources: docs/context-usage.md.
WINDOWS: Dict[str, int] = {
    "claude-haiku-4.5": 200_000,
    "claude-haiku-5.5": 1_000_000,
    "claude-sonnet-4": 200_000,
    "claude-sonnet-4.5": 200_000,
    "claude-sonnet-4.6": 1_000_000,
    "claude-sonnet-5": 1_000_000,
    "claude-sonnet-5.5": 1_000_000,
    "claude-sonnet-5.6": 1_000_000,
    "claude-opus-4.5": 200_000,
    "claude-opus-4.6": 1_000_000,
    "claude-opus-4.7": 1_000_000,
    "claude-opus-4.8": 1_000_000,
    "claude-opus-5": 1_000_000,
    "claude-opus-5.5": 1_000_000,
    "claude-opus-5.6": 1_000_000,
    "claude-fable-5": 1_000_000,
    "claude-fable-5.2": 1_000_000,
    "gpt-4.1": 1_047_576,
    "gpt-4o": 128_000,
    "gpt-5": 400_000,
    "gpt-5-mini": 400_000,
    "gpt-5.1": 400_000,
    "gpt-5.2": 400_000,
    "gpt-5.3-codex": 400_000,
    "gpt-5.4": 1_050_000,
    "gpt-5.4-mini": 400_000,
    "gpt-5.5": 1_050_000,
    "gpt-5.6-luna": 1_050_000,
    "gpt-5.6-terra": 1_050_000,
    "gpt-5.6-sol": 1_050_000,
    "gpt-6-luna": 1_050_000,
    "gpt-6.1-terra": 1_050_000,
    "gpt-6.1-sol": 1_050_000,
    "gemini-3-flash": 1_048_576,
    "gemini-3-flash-preview": 1_048_576,
    "gemini-3.1-pro": 1_048_576,
    "gemini-3.1-pro-preview": 1_048_576,
    "mai-code-2": 1_050_000,
    "mai-code-2-flash": 1_050_000,
}

# The marks requests are counted above (strictly), in percent.
THRESHOLDS = (20, 30)

# "claude-sonnet-4-5" is how the vendor's API spells "claude-sonnet-4.5".
_CLAUDE_HYPHEN_VERSION = re.compile(r"^(claude-[a-z]+-\d+)-(\d{1,2})$")


def window_for(model: str) -> Optional[int]:
    """The window of the model a request used, or None when it is not in the table."""
    return WINDOWS.get(_CLAUDE_HYPHEN_VERSION.sub(r"\1.\2", normalize(model)))


def context_pct(record: RequestRecord) -> Optional[float]:
    """The request's context %, one decimal; None when the prompt or the window is unknown."""
    window = window_for(record.model)
    tokens = record.context_tokens
    if window is None or not tokens or tokens < 0:
        return None
    return round(100.0 * tokens / window, 1)


def stats(records: Iterable[RequestRecord]) -> Dict[str, Any]:
    """Peak, average, median and the counts above each mark over a set of requests.

    Every figure is None when no request has a known context %; ``context_unknown_requests``
    says how many were left out.
    """
    values = []
    unknown = 0
    for r in records:
        pct = context_pct(r)
        if pct is None:
            unknown += 1
        else:
            values.append(pct)
    out: Dict[str, Any] = {
        "context_requests": len(values),
        "context_unknown_requests": unknown,
        "context_peak_pct": max(values) if values else None,
        "context_avg_pct": round(sum(values) / len(values), 1) if values else None,
        "context_median_pct": round(median(values), 1) if values else None,
    }
    for mark in THRESHOLDS:
        out["context_above_%d" % mark] = sum(v > mark for v in values) if values else None
    return out
