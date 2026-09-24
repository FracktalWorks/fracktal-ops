"""
Calibration layer — FC-7 / `ESTIMATION-ENGINE.md` §3.6.
=======================================================

    T_final    = a_time * T_model + b_time
    mass_final = a_mass * mass_model

**Defaults are a = 1, b = 0, and that must be literally true**: an
uncalibrated (machine, material) pair behaves exactly as the raw model,
never worse. `test_calibration.py` asserts it on the number, not on intent.

Confidence levels come straight from §3.6's table:

| samples | level | behaviour |
|---|---|---|
| 0       | `uncalibrated`   | quote, wider band |
| 1-19    | `uncalibrated`   | fit is not yet trusted — coefficients are NOT applied |
| >= 20   | `calibrated`     | apply the fit, report residual scatter |
| any, part outside the fitted envelope | `extrapolating` | route to human review |

The envelope check is the point: "a calibration fitted on 20-80 mm parts
says nothing about a 400 mm one, and the engine should say so rather than
extrapolate into a wrong price."

Two deliberate scope calls, both from the task brief:

  - The estimator is **stateless with respect to a live estimate**. The
    contract (§2, and `ESTIMATION-ENGINE.md` §2's design notes) says
    coefficients are "passed in by the backend, never looked up here", so
    `/estimate` applies whatever `calibration` block the request carried and
    never consults the store. The store below exists so the *fitting* half of
    the loop has somewhere to keep samples and so the service can be driven
    end to end in tests.
  - Every verified Tier 2 slice is logged here as a sample (E11,
    `main._log_calibration_sample`): the slice is `actual_*`, Tier 1 run at
    the settings the slicer actually applied is `model_*`. That is FC-7's
    "log every Tier 2 slice as a Tier 1 sample" and `ESTIMATION-ENGINE.md`
    §1.0's "free, continuous accuracy signal". Shop-floor actuals still come
    in through `POST /calibration/samples`.
"""

from __future__ import annotations

import json
import os
import sqlite3
import statistics
import threading
from dataclasses import asdict, dataclass, field
from typing import Iterable, Optional

import numpy as np

MIN_SAMPLES_FOR_FIT = 20

# Reported `expectedErrorPercent` when nothing has been fitted. These are the
# MEASURED uncalibrated bands from the research corpus (§5.2: 6.9 % time /
# 3.1 % material without supports, 16.5 % / 8.0 % with), rounded up to the
# spec's own published targets in ESTIMATION-ENGINE.md §7.2 (± 20 % time,
# ± 5 % mass uncalibrated) so the number we advertise is never tighter than
# the number the doc commits to.
UNCALIBRATED_TIME_ERROR_PERCENT = 20.0
UNCALIBRATED_MASS_ERROR_PERCENT = 5.0
# §7.2's volume-path row — geometry is near-exact, the uncertainty is in the
# admin's rates, not here.
UNCALIBRATED_VOLUME_PATH_ERROR_PERCENT = 15.0


@dataclass(frozen=True)
class Envelope:
    max_height_mm: Optional[float] = None
    max_volume_mm3: Optional[float] = None

    def contains(self, height_mm: float, volume_mm3: float) -> bool:
        if self.max_height_mm is not None and height_mm > self.max_height_mm:
            return False
        if self.max_volume_mm3 is not None and volume_mm3 > self.max_volume_mm3:
            return False
        return True


@dataclass(frozen=True)
class Calibration:
    """The contract's `calibration` request block, resolved."""

    time_a: float = 1.0
    time_b: float = 0.0
    mass_a: float = 1.0
    samples: int = 0
    envelope: Envelope = field(default_factory=Envelope)
    residual_percent: Optional[float] = None

    @property
    def is_fitted(self) -> bool:
        return self.samples >= MIN_SAMPLES_FOR_FIT

    @classmethod
    def from_request(cls, block: Optional[dict]) -> "Calibration":
        if not block:
            return cls()
        env = block.get("envelope") or {}
        return cls(
            time_a=float(block.get("timeA", 1.0)),
            time_b=float(block.get("timeB", 0.0)),
            mass_a=float(block.get("massA", 1.0)),
            samples=int(block.get("samples", 0) or 0),
            envelope=Envelope(
                max_height_mm=(
                    float(env["maxHeightMm"]) if env.get("maxHeightMm") is not None else None
                ),
                max_volume_mm3=(
                    float(env["maxVolumeMm3"]) if env.get("maxVolumeMm3") is not None else None
                ),
            ),
            residual_percent=(
                float(block["residualPercent"]) if block.get("residualPercent") is not None else None
            ),
        )

    def apply_time(self, t: float) -> float:
        """`T_final = a*T + b`, applied only once the fit is trusted."""
        if not self.is_fitted:
            return t
        return max(self.time_a * t + self.time_b, 0.0)

    def apply_mass(self, m: float) -> float:
        if not self.is_fitted:
            return m
        return max(self.mass_a * m, 0.0)

    def confidence(
        self,
        height_mm: float,
        volume_mm3: float,
        source: str,
        volume_path: bool = False,
    ) -> dict:
        """
        The contract's §3 `confidence` block.

        `source: "slicer"` implies `level: "measured"` — that is stated as a
        design note in `ESTIMATION-ENGINE.md` §2 and is not a judgement call.
        """
        if source == "slicer":
            return {
                "level": "measured",
                "expectedErrorPercent": 5,
                "calibrationSamples": self.samples,
                "warnings": [],
            }

        warnings: list[str] = []
        if self.is_fitted and not self.envelope.contains(height_mm, volume_mm3):
            level = "extrapolating"
            bits = []
            if self.envelope.max_height_mm is not None and height_mm > self.envelope.max_height_mm:
                bits.append(
                    f"part height {height_mm:.0f} mm exceeds the calibrated range "
                    f"(max {self.envelope.max_height_mm:.0f} mm)"
                )
            if (
                self.envelope.max_volume_mm3 is not None
                and volume_mm3 > self.envelope.max_volume_mm3
            ):
                bits.append(
                    f"part volume {volume_mm3:.0f} mm³ exceeds the calibrated range "
                    f"(max {self.envelope.max_volume_mm3:.0f} mm³)"
                )
            warnings.extend(bits)
            expected = None
        elif self.is_fitted:
            level = "calibrated"
            expected = self.residual_percent if self.residual_percent is not None else 8
        else:
            level = "uncalibrated"
            expected = (
                UNCALIBRATED_VOLUME_PATH_ERROR_PERCENT
                if volume_path
                else UNCALIBRATED_TIME_ERROR_PERCENT
            )
            if 0 < self.samples < MIN_SAMPLES_FOR_FIT:
                warnings.append(
                    f"{self.samples} calibration sample(s) — a fit is not applied "
                    f"below {MIN_SAMPLES_FOR_FIT}"
                )

        if level == "extrapolating":
            # Deliberately the widest band we publish: outside the fitted
            # envelope the engine does not claim to know.
            expected = max(
                UNCALIBRATED_TIME_ERROR_PERCENT,
                (self.residual_percent or 0.0) * 2,
            )

        return {
            "level": level,
            "expectedErrorPercent": round(float(expected), 1),
            "calibrationSamples": self.samples,
            "warnings": warnings,
        }


# --------------------------------------------------------------------- fitting


@dataclass(frozen=True)
class Sample:
    """One labelled `(geometry, parameters) -> (time, mass)` observation.

    `model_*` are what Tier 1 produced; `actual_*` are the Tier 2 slice or the
    shop-floor actual. `height_mm`/`volume_mm3` define the fitted envelope.
    """

    machine_key: str
    material_key: str
    model_time_s: float
    actual_time_s: float
    model_mass_g: float
    actual_mass_g: float
    height_mm: float
    volume_mm3: float
    geometry_hash: str = ""
    # Hash of the settings the sample was produced under. Part of the
    # store's identity: the same mesh sliced at 20 % and 80 % infill is two
    # samples, not one overwriting the other.
    settings_hash: str = ""
    source: str = "manual"   # "tier2" when logged from a real slice


def fit(samples: Iterable[Sample]) -> Calibration:
    """
    Least-squares fit of `T_actual = a*T_model + b` and `m_actual = a*m_model`
    (no intercept on mass — there is no fixed mass overhead on a print).

    Below `MIN_SAMPLES_FOR_FIT` the coefficients are still computed and
    returned so they can be inspected, but `Calibration.is_fitted` is false,
    so `apply_time`/`apply_mass` remain the identity. That is §3.6's "1-19:
    the fit is not yet trusted" expressed as behaviour rather than a label.
    """
    rows = list(samples)
    n = len(rows)
    if n == 0:
        return Calibration()

    t_model = np.array([s.model_time_s for s in rows], dtype=float)
    t_actual = np.array([s.actual_time_s for s in rows], dtype=float)
    m_model = np.array([s.model_mass_g for s in rows], dtype=float)
    m_actual = np.array([s.actual_mass_g for s in rows], dtype=float)

    if n >= 2 and float(np.ptp(t_model)) > 1e-9:
        A = np.vstack([t_model, np.ones(n)]).T
        (time_a, time_b), *_ = np.linalg.lstsq(A, t_actual, rcond=None)
    else:
        time_a = float(t_actual.sum() / t_model.sum()) if t_model.sum() > 0 else 1.0
        time_b = 0.0

    denom = float((m_model * m_model).sum())
    mass_a = float((m_model * m_actual).sum() / denom) if denom > 0 else 1.0

    fitted = time_a * t_model + time_b
    with np.errstate(divide="ignore", invalid="ignore"):
        residuals = np.where(t_actual > 0, np.abs(fitted - t_actual) / t_actual, 0.0)
    residual_percent = float(np.mean(residuals) * 100.0) if n else None

    return Calibration(
        time_a=float(time_a),
        time_b=float(time_b),
        mass_a=mass_a,
        samples=n,
        envelope=Envelope(
            max_height_mm=float(max(s.height_mm for s in rows)),
            max_volume_mm3=float(max(s.volume_mm3 for s in rows)),
        ),
        residual_percent=residual_percent,
    )


def bias_percent(samples: Iterable[Sample]) -> float:
    """Mean signed error of the raw model, in percent. FC-7's acceptance
    criterion is that the measured -5.5 % bias disappears after the fit."""
    rows = [s for s in samples if s.actual_time_s > 0]
    if not rows:
        return 0.0
    return statistics.mean(
        100.0 * (s.model_time_s - s.actual_time_s) / s.actual_time_s for s in rows
    )


# ----------------------------------------------------------------------- store


class SampleStore:
    """
    A small SQLite-backed sample store, keyed by `(machine, material)`.

    Not part of the wire contract — the contract passes coefficients in with
    every request. This exists so the fitting half of the loop has somewhere
    to accumulate samples and so `GET /calibration/{machine}/{material}` can
    show what a fit *would* be. SQLite because it needs no service, survives
    a restart, and handles the one-writer/many-reader shape this has.
    """

    def __init__(self, path: str = ":memory:"):
        self.path = path
        if path != ":memory:":
            os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._lock = threading.Lock()
        cols = {r[1] for r in self._conn.execute("PRAGMA table_info(samples)").fetchall()}
        if cols and "settings_hash" not in cols:
            # Pre-E11 schema: unique on (machine, material, geometry) only.
            # Kept under another name rather than dropped.
            self._conn.execute("ALTER TABLE samples RENAME TO samples_pre_e11")
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS samples (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                machine_key   TEXT NOT NULL,
                material_key  TEXT NOT NULL,
                geometry_hash TEXT NOT NULL DEFAULT '',
                settings_hash TEXT NOT NULL DEFAULT '',
                payload       TEXT NOT NULL,
                UNIQUE (machine_key, material_key, geometry_hash, settings_hash)
            )
            """
        )
        self._conn.commit()

    def add(self, sample: Sample) -> None:
        """Upsert — re-slicing the same geometry at the same settings
        replaces its sample rather than letting one popular part dominate the
        fit."""
        with self._lock:
            self._conn.execute(
                "INSERT INTO samples (machine_key, material_key, geometry_hash, settings_hash, payload) "
                "VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(machine_key, material_key, geometry_hash, settings_hash) "
                "DO UPDATE SET payload = excluded.payload",
                (sample.machine_key, sample.material_key, sample.geometry_hash,
                 sample.settings_hash, json.dumps(asdict(sample))),
            )
            self._conn.commit()

    def samples(self, machine_key: str, material_key: str) -> list[Sample]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT payload FROM samples WHERE machine_key = ? AND material_key = ?",
                (machine_key, material_key),
            ).fetchall()
        return [Sample(**json.loads(r[0])) for r in rows]

    def fit_for(self, machine_key: str, material_key: str) -> Calibration:
        return fit(self.samples(machine_key, material_key))

    def close(self) -> None:
        self._conn.close()
