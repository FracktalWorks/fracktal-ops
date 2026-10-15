"""Per-part slicer outcomes that are not service failures (#232).

When CuraEngine runs out of time on one part (slicer-service answers 504,
"CuraEngine did not finish within Ns"), the slicer itself is healthy: the
part is too heavy to slice automatically -- in practice support generation
over a large, rough, all-overhang surface. Treating that as an outage was
wrong in two ways:

- it counted toward SLICER_SERVICE_BREAKER, so a few heavy parts in a row
  could open the breaker and stop pricing for every customer;
- every retry (a config toggle, a page reload, a resubmit) burned another
  full slice budget (up to 180 s of CPU) on a part that will time out again.

Now a timeout becomes a 422 -- the "our engineers price this part" outcome
the customer page already handles (review before payment) -- and the exact
part + settings combination is remembered for a while so it isn't re-sliced.
In-process and best-effort, like the DFM analysis cache: a restart only
costs one more slow attempt.
"""

import threading
import time
import typing

SLICER_TIMEOUT_STATUS = 504
TOO_COMPLEX_TTL_S = 6 * 60 * 60
TOO_COMPLEX_MAX_ENTRIES = 1000

TOO_COMPLEX_MESSAGE = (
    "This part takes too long to slice automatically with these settings. "
    "Our engineers will price it."
)


def is_part_timeout(status_code: int) -> bool:
    """A slicer 504 is CuraEngine's own per-part time limit, not an outage."""
    return status_code == SLICER_TIMEOUT_STATUS


class TooComplexMemo:
    """Remembers part+settings keys whose slice timed out, for a TTL."""

    def __init__(self, ttl_s: float = TOO_COMPLEX_TTL_S, max_entries: int = TOO_COMPLEX_MAX_ENTRIES,
                 clock: typing.Callable[[], float] = time.monotonic):
        self._ttl_s = ttl_s
        self._max = max_entries
        self._clock = clock
        self._entries: typing.Dict[str, float] = {}
        self._lock = threading.Lock()

    def remember(self, key: str) -> None:
        with self._lock:
            if len(self._entries) >= self._max:
                # Drop the oldest entry; a bounded memo, not a source of truth.
                oldest = min(self._entries, key=self._entries.get)
                del self._entries[oldest]
            self._entries[key] = self._clock()

    def seen(self, key: str) -> bool:
        with self._lock:
            stamp = self._entries.get(key)
            if stamp is None:
                return False
            if self._clock() - stamp > self._ttl_s:
                del self._entries[key]
                return False
            return True


def part_key(part_id: str, settings: typing.Mapping[str, typing.Any]) -> str:
    """Same part + same slice-relevant settings -> same key."""
    return part_id + "|" + "|".join(f"{k}={settings[k]}" for k in sorted(settings))


TOO_COMPLEX = TooComplexMemo()
