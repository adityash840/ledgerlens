"""Execution-accuracy comparison of two result sets.

Two results match when every gold column can be paired with a distinct predicted column holding the same values,
and the rows then match (as a multiset, or in order when order matters). This tolerates column order, extra
columns (e.g. an added order count), different aliases and small rounding differences, but not wrong numbers,
wrong filters or missing rows.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

ABS_TOL = 0.011
REL_TOL = 0.002


def norm(v: Any) -> Any:
    if v is None:
        return None
    if isinstance(v, bool):
        return float(v)
    if isinstance(v, (int, float, Decimal)):
        return float(v)
    s = str(v).strip()
    try:
        return float(s)
    except ValueError:
        return s.lower()


def eq(a: Any, b: Any) -> bool:
    if isinstance(a, float) and isinstance(b, float):
        return abs(a - b) <= max(ABS_TOL, REL_TOL * max(abs(a), abs(b)))
    return bool(a == b)


def _key(v: Any) -> tuple[int, Any]:
    if v is None:
        return (0, 0)
    if isinstance(v, float):
        return (1, v)
    return (2, str(v))


def _same_values(a: list[Any], b: list[Any]) -> bool:
    return len(a) == len(b) and all(eq(x, y) for x, y in zip(sorted(a, key=_key), sorted(b, key=_key), strict=True))


def results_match(gold_rows: list[list[Any]], pred_rows: list[list[Any]], *, order_matters: bool = False) -> tuple[bool, str]:
    g = [[norm(v) for v in r] for r in gold_rows]
    p = [[norm(v) for v in r] for r in pred_rows]
    if len(g) != len(p):
        return False, f"row count {len(p)} != expected {len(g)}"
    if not g:
        return True, "both empty"
    n_gold, n_pred = len(g[0]), len(p[0])
    if n_pred < n_gold:
        return False, f"{n_pred} columns, expected at least {n_gold}"
    gold_cols = [[r[j] for r in g] for j in range(n_gold)]
    pred_cols = [[r[k] for r in p] for k in range(n_pred)]
    mapping: list[int] = []
    for j, gc in enumerate(gold_cols):
        k = next((k for k in range(n_pred) if k not in mapping and _same_values(gc, pred_cols[k])), None)
        if k is None:
            return False, f"no column matches expected column {j + 1} (sample {gc[:3]})"
        mapping.append(k)
    proj = [[r[k] for k in mapping] for r in p]
    if not order_matters:
        g = sorted(g, key=lambda r: [_key(v) for v in r])
        proj = sorted(proj, key=lambda r: [_key(v) for v in r])
    for a, b in zip(g, proj, strict=True):
        if not all(eq(x, y) for x, y in zip(a, b, strict=True)):
            return False, f"row mismatch: got {b[:4]}, expected {a[:4]}"
    return True, "match"
