import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import diagnose  # noqa: E402


def test_rolling7_matches_hand_calc():
    x = np.array([7, 0, 14, 0, 0, 0, 0, 7, 70])
    got = diagnose.rolling7(x)
    want = np.array([x[max(0, k - 6):k + 1].mean() for k in range(len(x))])
    np.testing.assert_allclose(got, want)
    assert got[6] == 3.0 and got[8] == 13.0  # (0+..+7+70)/7 = 91/7


def test_summarize_peak_and_half_life():
    t = np.arange(-180, 181)
    v = np.where(t < 0, 100.0, 10_000.0 * 0.5 ** (np.maximum(t, 0) / 10.0))
    s = diagnose.summarize(t, v)
    assert 0 <= s["peak7_t"] <= 6
    assert s["pre_median"] == 100.0
    assert 8 <= s["half_life_d"] <= 14
