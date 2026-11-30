"""
ML Pipeline for SpatialGrid occupancy estimation.

Pre-trains RandomForest (presence), GradientBoosting (count) and
IsolationForest (anomaly) on synthetic calibration data that follows
real 2.4 GHz RF absorption physics.
"""

from __future__ import annotations

import warnings
from typing import Any

import numpy as np
from sklearn.ensemble import (
    GradientBoostingRegressor,
    IsolationForest,
    RandomForestClassifier,
)
from sklearn.metrics import (
    accuracy_score,
    f1_score,
    mean_absolute_error,
    mean_squared_error,
    precision_score,
)
from sklearn.model_selection import train_test_split
from sklearn.preprocessing import StandardScaler

from . import signal_processing

# Feature names in the order the scaler / models expect them.
FEATURE_NAMES: list[str] = [
    "mean",
    "std",
    "variance",
    "min",
    "max",
    "range",
    "iqr",
    "baseline_drop",
    "fft_dominant_freq_power",
    "spectral_variance",
]


class OccupancyPipeline:
    """End-to-end ML pipeline for WiFi-RSSI-based room occupancy."""

    def __init__(self) -> None:
        self.presence_model: RandomForestClassifier | None = None
        self.counting_model: GradientBoostingRegressor | None = None
        self.anomaly_model: IsolationForest | None = None
        self.scaler: StandardScaler = StandardScaler()
        self._train_models()

    # ------------------------------------------------------------------
    # Training helpers
    # ------------------------------------------------------------------

    def _generate_training_data(
        self, n_samples: int = 2000
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """
        Generate realistic synthetic calibration data following RF physics.

        For each sample:
        * Pick a random person count in [0, 5].
        * Simulate a 60-sample RSSI sliding window reflecting that count.
        * Extract features via ``signal_processing.extract_features``.

        Returns ``(X, y_presence, y_count)`` where X has shape
        ``(n_samples, len(FEATURE_NAMES))``.
        """
        rng = np.random.default_rng(42)
        baseline = signal_processing.get_baseline()

        X_rows: list[list[float]] = []
        y_presence: list[int] = []
        y_count: list[int] = []

        for _ in range(n_samples):
            count = int(rng.integers(0, 6))  # 0-5 people

            # ----- Simulate RSSI buffer for this count --------------------
            # Base RSSI near baseline with small random offset.
            base_rssi = baseline + rng.uniform(-1.0, 1.0)

            # Human-body absorption: each person attenuates ~0.5-2.5 dBm.
            attenuation = count * rng.uniform(0.5, 2.5)
            mean_rssi = base_rssi - attenuation

            # Noise / std increases with more people (body movement).
            base_std = rng.uniform(0.2, 0.7) + count * rng.uniform(0.3, 1.0)

            window_size = 60
            rssi_window = rng.normal(loc=mean_rssi, scale=max(base_std, 0.1), size=window_size).tolist()

            features = signal_processing.extract_features(rssi_window)
            row = [features[f] for f in FEATURE_NAMES]
            X_rows.append(row)
            y_presence.append(int(count > 0))
            y_count.append(count)

        return (
            np.array(X_rows, dtype=np.float64),
            np.array(y_presence, dtype=np.int32),
            np.array(y_count, dtype=np.int32),
        )

    def _train_models(self) -> None:
        """Train all three models on generated calibration data."""
        X, y_presence, y_count = self._generate_training_data(n_samples=2000)

        # Fit scaler
        self.scaler.fit(X)
        X_scaled = self.scaler.transform(X)

        # Split for quick eval
        (
            X_train,
            X_test,
            y_pres_train,
            y_pres_test,
            y_cnt_train,
            y_cnt_test,
        ) = train_test_split(
            X_scaled, y_presence, y_count, test_size=0.2, random_state=42
        )

        # --- Presence model (binary classification) -----------------------
        self.presence_model = RandomForestClassifier(
            n_estimators=100, max_depth=8, random_state=42, n_jobs=-1
        )
        self.presence_model.fit(X_train, y_pres_train)
        pres_acc = accuracy_score(y_pres_test, self.presence_model.predict(X_test))
        print(f"[OccupancyPipeline] Presence model accuracy: {pres_acc:.3f}")

        # --- Counting model (regression) ----------------------------------
        self.counting_model = GradientBoostingRegressor(
            n_estimators=150, max_depth=5, learning_rate=0.1, random_state=42
        )
        self.counting_model.fit(X_train, y_cnt_train)
        cnt_mae = mean_absolute_error(
            y_cnt_test, self.counting_model.predict(X_test)
        )
        print(f"[OccupancyPipeline] Counting model MAE: {cnt_mae:.3f}")

        # --- Anomaly model (unsupervised) ---------------------------------
        self.anomaly_model = IsolationForest(
            n_estimators=100, contamination=0.05, random_state=42
        )
        self.anomaly_model.fit(X_scaled)
        print("[OccupancyPipeline] Anomaly model fitted.")

    # ------------------------------------------------------------------
    # Inference
    # ------------------------------------------------------------------

    def _features_to_array(self, features: dict[str, float]) -> np.ndarray:
        """Convert a feature dict to a scaled 2-D array for prediction.

        Normalizes absolute dBm features (mean, min, max) onto the training
        reference baseline (-45.0 dBm) using ``baseline_drop`` so rooms with
        different resting RSSI levels (e.g. -60 dBm or -75 dBm) are classified
        purely by attenuation drop and signal variance.
        """
        mean_val = features.get("mean", -45.0)
        drop_val = features.get("baseline_drop", 0.0)
        ref_mean = -45.0 + drop_val
        shift = ref_mean - mean_val

        normalized = dict(features)
        normalized["mean"] = ref_mean
        if "min" in normalized:
            normalized["min"] = normalized["min"] + shift
        if "max" in normalized:
            normalized["max"] = normalized["max"] + shift

        row = np.array(
            [[normalized.get(f, 0.0) for f in FEATURE_NAMES]], dtype=np.float64
        )
        return self.scaler.transform(row)

    def predict_presence(self, features: dict[str, float]) -> tuple[bool, float]:
        """
        Predict whether the room is occupied.

        Returns
        -------
        tuple[bool, float]
            ``(is_occupied, confidence)`` where confidence ∈ [0, 1].
        """
        X = self._features_to_array(features)
        proba = self.presence_model.predict_proba(X)[0]  # type: ignore[union-attr]
        pred_class = int(np.argmax(proba))
        confidence = float(proba[pred_class])
        return bool(pred_class == 1), confidence

    def predict_count(self, features: dict[str, float]) -> tuple[int, float]:
        """
        Estimate the number of people (0-5).

        Returns
        -------
        tuple[int, float]
            ``(estimated_people, confidence)`` where confidence ∈ [0, 1].
        """
        X = self._features_to_array(features)
        raw = float(self.counting_model.predict(X)[0])  # type: ignore[union-attr]
        estimated = int(np.clip(round(raw), 0, 5))

        # Derive a rough confidence from how close the raw prediction is to the
        # nearest integer (tighter ⇒ more confident).
        residual = abs(raw - estimated)
        confidence = float(np.clip(1.0 - residual, 0.0, 1.0))

        return estimated, confidence

    def detect_anomaly(self, features: dict[str, float]) -> tuple[bool, str]:
        """
        Run anomaly detection on the current feature set.

        Returns
        -------
        tuple[bool, str]
            ``(is_anomaly, description)``
        """
        X = self._features_to_array(features)
        score = self.anomaly_model.score_samples(X)[0]  # type: ignore[union-attr]
        pred = self.anomaly_model.predict(X)[0]  # type: ignore[union-attr]
        is_anomaly = bool(pred == -1)

        if not is_anomaly:
            return False, "Normal"

        # Build a human-readable description.
        reasons: list[str] = []
        baseline = signal_processing.get_baseline()
        drop = features.get("baseline_drop", 0.0)
        std = features.get("std", 0.0)

        if drop < -10:
            reasons.append(f"Sudden large RSSI drop ({drop:+.1f} dBm from baseline)")
        if std > 5.0:
            reasons.append(f"Unusual variance spike (std={std:.2f})")
        if features.get("range", 0.0) > 15.0:
            reasons.append(f"Extreme range ({features['range']:.1f} dBm)")

        description = "; ".join(reasons) if reasons else f"Anomaly detected (score={score:.3f})"
        return True, description

    def forecast_trend(self, history: list[dict[str, Any]]) -> dict[str, Any]:
        """
        Simple linear-regression trend over recent occupancy history.

        Parameters
        ----------
        history : list[dict]
            List of ``{"timestamp": <float/iso>, "count": int}`` entries.

        Returns
        -------
        dict
            ``{"trend": "increasing"/"decreasing"/"stable", "next_estimate": float}``
        """
        if len(history) < 2:
            count_val = float(history[0].get("count", history[0].get("estimated_count", 0))) if history else 0.0
            return {"trend": "stable", "next_estimate": count_val}

        counts = np.array(
            [float(h.get("count", h.get("estimated_count", 0))) for h in history],
            dtype=np.float64,
        )
        x = np.arange(len(counts), dtype=np.float64)

        # Fit y = mx + b
        coeffs = np.polyfit(x, counts, deg=1)
        slope = float(coeffs[0])
        next_estimate = float(np.polyval(coeffs, len(counts)))
        next_estimate = max(0.0, min(next_estimate, 5.0))

        if slope > 0.15:
            trend = "increasing"
        elif slope < -0.15:
            trend = "decreasing"
        else:
            trend = "stable"

        return {"trend": trend, "next_estimate": round(next_estimate, 2)}

    def evaluate_models(
        self,
        X_test: np.ndarray,
        y_presence: np.ndarray,
        y_count: np.ndarray,
    ) -> dict[str, float]:
        """
        Evaluate presence and counting models on held-out data.

        Returns
        -------
        dict
            Keys: accuracy, precision, f1, mae, rmse.
        """
        X_scaled = self.scaler.transform(X_test)

        # Presence
        pres_pred = self.presence_model.predict(X_scaled)  # type: ignore[union-attr]
        accuracy = float(accuracy_score(y_presence, pres_pred))
        precision = float(
            precision_score(y_presence, pres_pred, zero_division=0)
        )
        f1 = float(f1_score(y_presence, pres_pred, zero_division=0))

        # Count
        cnt_pred = self.counting_model.predict(X_scaled)  # type: ignore[union-attr]
        mae = float(mean_absolute_error(y_count, cnt_pred))
        rmse = float(np.sqrt(mean_squared_error(y_count, cnt_pred)))

        return {
            "accuracy": round(accuracy, 4),
            "precision": round(precision, 4),
            "f1": round(f1, 4),
            "mae": round(mae, 4),
            "rmse": round(rmse, 4),
        }


# ---------------------------------------------------------------------------
# Module-level singleton
# ---------------------------------------------------------------------------
print("[ml_pipeline] Initialising OccupancyPipeline …")
pipeline = OccupancyPipeline()
print("[ml_pipeline] OccupancyPipeline ready.")
