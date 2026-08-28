"""
resolve.py — shared "resolve by id, label, or keyword" lookup.

pricing.py independently re-implemented the same fetch-all-then-Python-
filter matching pattern five separate times (process, material, machine,
precision, and ParameterSet resolution) -- each a `next((x for x in rows
if x.id == ref or x.label.lower() == ref.lower() ...), None)` generator
expression, subtly different in which attribute name it compared against
and whether it also allowed a substring/keyword match. One shared helper,
used at all five call sites, so a fix to the matching logic (or its
semantics) only has to happen once.

Kept intentionally generic over Prisma row objects (duck-typed via
getattr, not typed to any specific model) -- it doesn't know or care
whether it's resolving a Material, Machine, Process, PrecisionOption, or
ParameterSet, only that each candidate has an `id` and some label
attribute.
"""

from typing import Any, Optional, Sequence


def resolve_by_id_or_label(
    items: Sequence[Any],
    ref: Optional[str],
    *,
    label_attr: str = "name",
    match_id: bool = True,
    allow_substring: bool = False,
) -> Optional[Any]:
    """
    Resolve `ref` (a DB UUID, a display label, or -- when
    `allow_substring` -- a bare keyword contained in the label) against
    already-fetched `items`, returning the first match or None.

    Matches each candidate in list order using the SAME per-item
    precedence pricing.py's original inline generator expressions used
    (id match, then exact label match, then substring match) rather than
    doing three separate passes over the whole list -- this preserves the
    exact original tie-break behavior when more than one item could
    satisfy different conditions (a single per-item "or", evaluated in
    iteration order, not "try every item's id first, then every item's
    label").

    `match_id=False` for callers (ParameterSet) where `ref` is never
    expected to equal a candidate's own id -- only invented here because
    the DFM `ParameterSet` resolution never had an id-comparison branch
    in the original code, not because id-matching is unsafe there.
    """
    if not ref:
        return None
    ref_lower = ref.strip().lower()
    for item in items:
        if match_id and getattr(item, "id", None) == ref:
            return item
        label = getattr(item, label_attr, None)
        if label is not None:
            label_lower = label.strip().lower()
            if label_lower == ref_lower:
                return item
            if allow_substring and ref_lower in label_lower:
                return item
    return None
