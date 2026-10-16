"""One way to turn a quote's precision reference into a PrecisionOption.

A reference is a PrecisionOption id (what the customer page sends now), a
label ("Standard"), or a legacy UI code "1"/"2"/"3" (Draft/Standard/High)
that the customer page sent until 2026-10-16. The codes matched no label --
"2" is a substring of none of Draft/Standard/High -- so every such quote was
priced with no precision at all (default 0.2 mm layer, multiplier 1.0)
whatever resolution the customer chose, and its order item never got a
precision label (found in the 2026-10-16 DB review).
"""

import typing

from app.services.resolve import resolve_by_id_or_label

LEGACY_PRECISION_CODES = {"1": "draft", "2": "standard", "3": "high"}


def normalize_precision_ref(ref: typing.Optional[str]) -> typing.Optional[str]:
    if ref is None:
        return None
    ref = str(ref).strip()
    return LEGACY_PRECISION_CODES.get(ref, ref) or None


def resolve_precision(options: typing.Sequence[typing.Any], ref: typing.Optional[str]) -> typing.Optional[typing.Any]:
    return resolve_by_id_or_label(options, normalize_precision_ref(ref), label_attr="label", allow_substring=True)
