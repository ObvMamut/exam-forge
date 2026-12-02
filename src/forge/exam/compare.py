"""Tolerant equality for ``forge verify`` checks.

``close`` is strict wherever a lenient answer could hide a wrong correction:
nan and infinities never match, shapes must agree (no broadcasting), integers
match exactly, pandas labels must agree, a bool only matches a bool, and a
string only matches an equal string.
"""

from __future__ import annotations

import cmath
import math
from collections.abc import Mapping, Sequence
from numbers import Integral, Number
from types import SimpleNamespace
from typing import Any

import numpy as np
import pandas as pd

_NUMERIC_KINDS = "iufc"  # signed, unsigned, float, complex
_INT_KINDS = "iu"
_LABELLED = (pd.Series, pd.DataFrame)


def close(a: Any, b: Any, rel: float, abs: float) -> bool:
    """True if ``a`` matches ``b`` within ``rel`` and ``abs``, as ``math.isclose``.

    Numbers, numpy arrays and pandas objects (via ``.to_numpy()``) compare
    numerically, but exactly when both sides are integer-typed. When both sides
    are a Series or DataFrame, the index labels (and the columns) must match
    too, by value. Sequences (lists, tuples, deques) compare elementwise, and so do mappings and
    namespaces (same keys, a bool key never equals 1; values by ``close``); bools and strings
    exactly; anything else with the expected value's own ``__eq__``, which must answer a real bool.
    """
    if not (0 <= rel < math.inf and 0 <= abs < math.inf):
        raise ValueError(f"tolerances must be finite and non-negative, got rel={rel}, abs={abs}")
    return _close(a, b, rel, abs)


def _plain(x: Any) -> Any:
    if isinstance(x, np.ma.MaskedArray):
        x = np.ma.getdata(x)  # masked elements were refused by _close
    if isinstance(x, (pd.Series, pd.DataFrame, pd.Index)):
        x = x.to_numpy()
    if isinstance(x, np.ndarray) and x.ndim == 0:
        x = x[()]
    return x


def _same_labels(a: Any, b: Any, rel: float, atol: float) -> bool:
    """Index labels, and columns for two DataFrames, equal by value (not by dtype)."""
    pairs = [(a.index, b.index)]
    if isinstance(a, pd.DataFrame) and isinstance(b, pd.DataFrame):
        pairs.append((a.columns, b.columns))
    return all(_close(x.to_numpy(), y.to_numpy(), rel, atol) for x, y in pairs)


def _close(a: Any, b: Any, rel: float, atol: float) -> bool:
    if np.ma.is_masked(a) or np.ma.is_masked(b):
        return False  # a masked element is hidden from .all(), so it cannot be compared
    if isinstance(a, _LABELLED) and isinstance(b, _LABELLED) and not _same_labels(a, b, rel, atol):
        return False
    a, b = _plain(a), _plain(b)
    if isinstance(a, np.ndarray) and isinstance(b, np.ndarray):
        return _close_arrays(a, b, rel, atol)
    if _is_sequence(a) or _is_sequence(b):
        if not (_is_sequence(a) and _is_sequence(b)) or len(a) != len(b):
            return False
        return all(_close(x, y, rel, atol) for x, y in zip(a, b))
    if isinstance(a, SimpleNamespace) and isinstance(b, SimpleNamespace):
        a, b = vars(a), vars(b)
    if isinstance(a, Mapping) and isinstance(b, Mapping):
        if {_key(k) for k in a} != {_key(k) for k in b}:
            return False
        return all(_close(a[k], b[k], rel, atol) for k in a)
    if isinstance(a, (bool, np.bool_)) or isinstance(b, (bool, np.bool_)):
        return isinstance(a, (bool, np.bool_)) and isinstance(b, (bool, np.bool_)) and bool(a) == bool(b)
    if isinstance(a, str) or isinstance(b, str):
        return isinstance(a, str) and isinstance(b, str) and a == b
    if isinstance(a, Integral) and isinstance(b, Integral):  # bools are handled above
        return bool(a == b)
    if isinstance(a, Number) and isinstance(b, Number):
        return _close_numbers(a, b, rel, atol)
    # Only the expected value's own __eq__ decides (``b`` is the expected side). A plain ``a == b``
    # falls back to the reflected ``a.__eq__`` when ``b`` answers NotImplemented, which lets a lax
    # ``got`` (unittest.mock.ANY) match anything, and a reflected call from a subclass of the
    # expected type would let a class of the code under test decide. Containers are compared
    # element-wise above, so dict vs Counter and the like need no reflected call.
    return _true(type(b).__eq__(b, a))


def _true(result: Any) -> bool:
    return result is True or (isinstance(result, np.bool_) and bool(result))


def _is_sequence(x: Any) -> bool:
    return isinstance(x, (np.ndarray, Sequence)) and not isinstance(x, (str, bytes, bytearray))


def _key(k: Any) -> tuple[bool, Any]:
    """A mapping key tagged so that a bool never equals the int 1."""
    return isinstance(k, (bool, np.bool_)), k


def _close_numbers(a: Number, b: Number, rel: float, atol: float) -> bool:
    x, y = complex(a), complex(b)  # type: ignore[arg-type]
    if not (cmath.isfinite(x) and cmath.isfinite(y)):
        return False
    if x.imag == 0 and y.imag == 0:
        return math.isclose(x.real, y.real, rel_tol=rel, abs_tol=atol)
    return cmath.isclose(x, y, rel_tol=rel, abs_tol=atol)


def _close_arrays(a: np.ndarray, b: np.ndarray, rel: float, atol: float) -> bool:
    if a.shape != b.shape:
        return False
    ka, kb = a.dtype.kind, b.dtype.kind
    if ka in _INT_KINDS and kb in _INT_KINDS:
        return bool(np.array_equal(a, b))
    if ka in _NUMERIC_KINDS and kb in _NUMERIC_KINDS:
        dtype = np.complex128 if "c" in (ka, kb) else np.float64  # no unsigned wrap-around
        x, y = a.astype(dtype), b.astype(dtype)
        if not (np.isfinite(x).all() and np.isfinite(y).all()):
            return False
        # math.isclose, elementwise: |x - y| <= max(rel * max(|x|, |y|), abs).
        tol = np.maximum(rel * np.maximum(np.abs(x), np.abs(y)), atol)
        return bool((np.abs(x - y) <= tol).all())
    exact = "bmM"  # bool, timedelta, datetime
    if ka == kb and ka in exact:
        return bool(np.array_equal(a, b))
    if "O" not in (ka, kb) and (ka in exact or kb in exact):
        return False  # e.g. bool against int
    return all(_close(x, y, rel, atol) for x, y in zip(a.ravel().tolist(), b.ravel().tolist()))
