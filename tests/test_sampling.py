"""Exercise the source visitors receive, including boundary conditions."""

import math
from pathlib import Path
from runpy import run_path

import pytest


@pytest.fixture(scope="module")
def distribution():
    return run_path(str(Path("downloads/distribution.py")))["distribution"]


@pytest.mark.parametrize("t", [0, 1e-10, 0.5, 1.0, 2, 1e6])
def test_normalized(distribution, t):
    for k in range(1, 6):
        for p in [0.01, 0.6, 0.9, 1]:
            values = distribution([4, 3, 2, 1, 0], t, k, p)
            assert math.fsum(values) == pytest.approx(1, abs=1e-12)
            assert all(0 <= v <= 1 for v in values)
            assert sum(v > 0 for v in values) <= k


def test_order_and_truncation(distribution):
    assert distribution([0, 4, 1, 3, 2])[1] == pytest.approx(0.636408646559)
    assert distribution([4, 3, 2, 1, 0], 2)[0] == pytest.approx(0.428655528777)
    assert distribution([2, 2, 2], 0, 3, 1) == [1, 0, 0]
    assert distribution([2, 2, 2, 2], 1, 4, 0.5) == [0.5, 0.5, 0, 0]
    values = distribution([1000, 999, 998, 997, 996], p=0.8)
    assert values == pytest.approx([0.73105858, 0.26894142, 0, 0, 0])


@pytest.mark.parametrize("args", [(-1, 5, 1), (1, 0, 1), (1, 1.5, 1), (1, 3, 0), (1, 6, 1)])
def test_invalid(distribution, args):
    with pytest.raises(ValueError):
        distribution([4, 3, 2, 1, 0], *args)
