"""Self-contained statistical primitives (no scipy dependency).

We implement the few distributions the detection battery needs, ported from
standard Numerical-Recipes-style algorithms, so geng-pro core runs on any
machine with only numpy. scipy, if installed, is preferred automatically.

All functions are validated against scipy in tests/test_stats.py.
"""
from __future__ import annotations

import math

try:  # prefer scipy when available (extended tier) -- core works without it
    from scipy import stats as _sp  # type: ignore
    _HAVE_SCIPY = True
except Exception:  # pragma: no cover
    _sp = None
    _HAVE_SCIPY = False

_EPS = 3.0e-12
_FPMIN = 1.0e-300
_ITMAX = 300


# --------------------------------------------------------------------------
# Incomplete gamma  ->  chi-square and Poisson
# --------------------------------------------------------------------------
def _gser(a, x):
    """Lower regularized incomplete gamma P(a,x) via series (good for x < a+1)."""
    if x <= 0.0:
        return 0.0
    ap = a
    summ = 1.0 / a
    delta = summ
    for _ in range(_ITMAX):
        ap += 1.0
        delta *= x / ap
        summ += delta
        if abs(delta) < abs(summ) * _EPS:
            break
    return summ * math.exp(-x + a * math.log(x) - math.lgamma(a))


def _gcf(a, x):
    """Upper regularized incomplete gamma Q(a,x) via continued fraction (x >= a+1)."""
    b = x + 1.0 - a
    c = 1.0 / _FPMIN
    d = 1.0 / b
    h = d
    for i in range(1, _ITMAX):
        an = -i * (i - a)
        b += 2.0
        d = an * d + b
        if abs(d) < _FPMIN:
            d = _FPMIN
        c = b + an / c
        if abs(c) < _FPMIN:
            c = _FPMIN
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < _EPS:
            break
    return math.exp(-x + a * math.log(x) - math.lgamma(a)) * h


def gammp(a, x):
    """Lower regularized incomplete gamma P(a, x)."""
    if x < 0.0 or a <= 0.0:
        raise ValueError("gammp domain")
    if x == 0.0:
        return 0.0
    if x < a + 1.0:
        return _gser(a, x)
    return 1.0 - _gcf(a, x)


def gammq(a, x):
    """Upper regularized incomplete gamma Q(a, x) = 1 - P(a, x)."""
    if x < 0.0 or a <= 0.0:
        raise ValueError("gammq domain")
    if x == 0.0:
        return 1.0
    if x < a + 1.0:
        return 1.0 - _gser(a, x)
    return _gcf(a, x)


def chi2_sf(stat, df):
    """Survival function P(X > stat) for chi-square with df degrees of freedom."""
    if df <= 0:
        return float("nan")
    if stat <= 0:
        return 1.0
    if _HAVE_SCIPY:
        return float(_sp.chi2.sf(stat, df))
    return gammq(df / 2.0, stat / 2.0)


def poisson_sf_inclusive(k, mu):
    """P(X >= k) for Poisson(mu).  P(X>=k) = gammp(k, mu) for integer k >= 1."""
    if k <= 0:
        return 1.0
    if mu <= 0:
        return 0.0
    if _HAVE_SCIPY:
        return float(_sp.poisson.sf(k - 1, mu))
    return gammp(float(k), mu)


# --------------------------------------------------------------------------
# Incomplete beta  ->  binomial tail
# --------------------------------------------------------------------------
def _betacf(a, b, x):
    qab = a + b
    qap = a + 1.0
    qam = a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    if abs(d) < _FPMIN:
        d = _FPMIN
    d = 1.0 / d
    h = d
    for m in range(1, _ITMAX):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < _FPMIN:
            d = _FPMIN
        c = 1.0 + aa / c
        if abs(c) < _FPMIN:
            c = _FPMIN
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < _FPMIN:
            d = _FPMIN
        c = 1.0 + aa / c
        if abs(c) < _FPMIN:
            c = _FPMIN
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < _EPS:
            break
    return h


def betai(a, b, x):
    """Regularized incomplete beta function I_x(a, b)."""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    bt = math.exp(
        math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b)
        + a * math.log(x) + b * math.log(1.0 - x)
    )
    if x < (a + 1.0) / (a + b + 2.0):
        return bt * _betacf(a, b, x) / a
    return 1.0 - bt * _betacf(b, a, 1.0 - x) / b


def binom_sf_inclusive(k, n, p):
    """P(X >= k) for Binomial(n, p)."""
    if k <= 0:
        return 1.0
    if k > n:
        return 0.0
    if _HAVE_SCIPY:
        return float(_sp.binom.sf(k - 1, n, p))
    return betai(float(k), float(n - k + 1), p)


def binom_cdf(k, n, p):
    """P(X <= k) for Binomial(n, p)."""
    if k < 0:
        return 0.0
    if k >= n:
        return 1.0
    return 1.0 - binom_sf_inclusive(k + 1, n, p)


# --------------------------------------------------------------------------
# Kolmogorov-Smirnov (one-sample, fully specified distribution)
# --------------------------------------------------------------------------
def _kolmogorov(t):
    """Q_KS(t) = P(sup|...| > t) asymptotic series."""
    if t <= 0:
        return 1.0
    if t < 0.2:
        return 1.0
    s = 0.0
    a = -2.0 * t * t
    sign = 1.0
    for j in range(1, 101):
        term = sign * math.exp(a * j * j)
        s += term
        if abs(term) < 1e-12:
            break
        sign = -sign
    return max(0.0, min(1.0, 2.0 * s))


def ks_uniform_sf(values, lo=0.0, hi=1.0):
    """One-sample KS test of `values` against Uniform(lo, hi).

    Returns (D, p_value). Distribution is fully specified (no params fit),
    so the p-value is valid.
    """
    import numpy as np

    x = np.sort(np.asarray([v for v in values if v is not None], dtype=float))
    n = x.size
    if n == 0:
        return float("nan"), float("nan")
    u = (x - lo) / (hi - lo)
    u = np.clip(u, 0.0, 1.0)
    i = np.arange(1, n + 1)
    d_plus = float(np.max(i / n - u))
    d_minus = float(np.max(u - (i - 1) / n))
    d = max(d_plus, d_minus)
    if _HAVE_SCIPY:
        try:
            return d, float(_sp.kstest(u, "uniform").pvalue)
        except Exception:
            pass
    sqn = math.sqrt(n)
    t = (sqn + 0.12 + 0.11 / sqn) * d
    return d, _kolmogorov(t)


def cohens_w(chi2, n):
    """Effect size for a chi-square goodness-of-fit test."""
    if n <= 0:
        return 0.0
    return math.sqrt(max(0.0, chi2) / n)


HAVE_SCIPY = _HAVE_SCIPY
