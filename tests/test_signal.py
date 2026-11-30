"""Signal processing tests for SpatialGrid.

Covers: feature extraction shape, baseline calibration, FFT features.
"""
import pytest
import numpy as np
import math

from server.signal_processing import extract_features, set_baseline, get_baseline


class TestFeatureExtraction:
    """Feature extraction from RSSI buffers."""

    def test_feature_extraction_shape(self):
        """Pass 60 RSSI values, verify all expected feature keys are present."""
        rssi_buffer = [float(-50 + np.random.normal(0, 2)) for _ in range(60)]
        features = extract_features(rssi_buffer)

        expected_keys = {
            "mean", "std", "variance", "min", "max", "range", "iqr",
            "baseline_drop",
            "fft_dominant_freq_power", "spectral_variance"
        }

        missing = expected_keys - set(features.keys())
        assert len(missing) == 0, f"Missing feature keys: {missing}"

        # All values should be numeric
        for key, val in features.items():
            assert isinstance(val, (int, float, np.floating, np.integer)), (
                f"Feature '{key}' has non-numeric value: {val} (type {type(val)})"
            )

    def test_feature_extraction_values_sane(self):
        """Verify that feature values are mathematically correct for a known buffer."""
        # Constant buffer: std=0, range=0
        constant_buffer = [-50.0] * 60
        features = extract_features(constant_buffer)

        assert abs(features["mean"] - (-50.0)) < 0.01
        assert features["std"] < 0.01
        assert features["range"] < 0.01
        assert features["min"] == pytest.approx(-50.0, abs=0.01)
        assert features["max"] == pytest.approx(-50.0, abs=0.01)


class TestBaselineCalibration:
    """Baseline management tests."""

    def test_baseline_calibration(self):
        """Set baseline to -50, verify baseline_drop computed correctly."""
        original = get_baseline()
        try:
            set_baseline(-50.0)
            assert get_baseline() == -50.0

            # Buffer with mean around -55 → baseline_drop should be ~ -5
            buffer = [-55.0] * 60
            features = extract_features(buffer)
            expected_drop = -55.0 - (-50.0)  # = -5.0
            assert abs(features["baseline_drop"] - expected_drop) < 0.5, (
                f"baseline_drop={features['baseline_drop']}, expected≈{expected_drop}"
            )
        finally:
            set_baseline(original)  # restore


class TestFFTFeatures:
    """FFT / frequency-domain feature tests."""

    def test_fft_features(self):
        """Pass a known sinusoidal RSSI pattern, verify FFT detects dominant frequency."""
        # Create a sinusoidal signal at known frequency
        # 60 samples at 1 Hz sampling → 60 seconds window
        # Inject a 0.1 Hz sine wave (period = 10 samples)
        t = np.arange(60)
        freq_hz = 0.1  # 0.1 Hz → period of 10 samples
        signal = -50.0 + 5.0 * np.sin(2 * np.pi * freq_hz * t)
        buffer = [float(s) for s in signal]

        features = extract_features(buffer)

        # FFT dominant frequency power should be significant (not near-zero)
        assert features["fft_dominant_freq_power"] > 0.1, (
            f"FFT dominant freq power too low: {features['fft_dominant_freq_power']}"
        )

        # Spectral variance should be non-zero for a sinusoidal signal
        assert features["spectral_variance"] > 0, (
            f"Spectral variance should be > 0, got {features['spectral_variance']}"
        )

    def test_fft_flat_signal(self):
        """A flat (DC-only) signal should have near-zero dominant freq power."""
        buffer = [-50.0] * 60
        features = extract_features(buffer)
        # For a perfectly flat signal, FFT excluding DC should be near-zero
        assert features["fft_dominant_freq_power"] < 1.0, (
            f"Flat signal FFT power should be near-zero, got {features['fft_dominant_freq_power']}"
        )
