"""
Conditional Q4->Q1 rule backtest for DryBulk.

Three strategies compared against each other:
  1. Buy-and-hold: long year-round.
  2. Unconditional Flat-Q4: long Jan-Sep, flat Q4. The original industry rule.
  3. Conditional Flat-Q4 + Conditional-Q1: always flat Q4. For Q1 of year
     Y+1, condition on the sign of Y's Q4 total return. If Y Q4 return < 0,
     stay flat through Q1 of Y+1 as well (sit out two consecutive quarters,
     Oct-Mar). Otherwise hold Q1 as normal. Implementable in real time
     because the Q4 return is fully known by end of December, before Q1
     starts.

Each strategy run on four samples:
  (a) Full 22-year sample.
  (b) Trim two worst Q4s only (2008, 2015).
  (c) Trim two best Q4s only (2013, 2020).
  (d) Symmetric trim (worst 2 + best 2).

Metrics: ann_return, ann_vol, Sharpe, max_drawdown, total_return. Plus
paired-year bootstrap p-values for Conditional vs Buy-and-hold and
Conditional vs Flat-Q4-unconditional on each sample.
"""
from __future__ import annotations
import sys
sys.path.insert(0, "scripts")
from strategy_backtest import load_portfolio_returns, annual_simple_returns, bootstrap_gap_pvalue
import pandas as pd
import numpy as np
from pathlib import Path
from datetime import date

REPO = Path(".").resolve()


def q4_sign_by_year(r: pd.Series) -> pd.Series:
    """Returns a Series indexed by calendar year holding sign of that year's Q4 total return."""
    q4 = r[r.index.month.isin([10, 11, 12])]
    annual_log = q4.resample("YE").sum()
    sign = np.sign(np.exp(annual_log) - 1)
    return pd.Series(sign.values, index=annual_log.index.year)


def make_mask(r: pd.Series, strategy: str) -> pd.Series:
    """Return a 1/0 mask aligned to r's index for the chosen strategy."""
    dates = r.index
    months = dates.month
    years = dates.year
    if strategy == "buy_and_hold":
        return pd.Series(1.0, index=dates)
    if strategy == "flat_q4_unconditional":
        return pd.Series((~months.isin([10, 11, 12])).astype(float), index=dates)
    if strategy == "conditional":
        q4_signs = q4_sign_by_year(r)
        in_q4 = months.isin([10, 11, 12])
        in_q1 = months.isin([1, 2, 3])
        # For each date in Q1 of year Y, look up sign of year (Y-1) Q4
        prev_year = years - 1
        prev_q4_sign = pd.Series(prev_year, index=dates).map(q4_signs).fillna(0.0)
        # Flat in Q4 always; flat in Q1 if prev year's Q4 was negative
        flat = in_q4 | (in_q1 & (prev_q4_sign < 0))
        return pd.Series((~flat).astype(float), index=dates)
    raise ValueError(strategy)


def perf(x: pd.Series) -> dict:
    r = x.dropna()
    years = len(r) / 252.0
    cum = r.sum()
    total = np.exp(cum) - 1
    ann = np.exp(cum / years) - 1 if years > 0 else np.nan
    vol = r.std() * np.sqrt(252)
    sharpe = ann / vol if vol > 0 else np.nan
    wealth = np.exp(r.cumsum())
    peak = wealth.cummax()
    max_dd = (wealth / peak - 1).min()
    return {
        "ann_return": round(ann, 4),
        "ann_vol": round(vol, 4),
        "sharpe": round(sharpe, 3),
        "max_drawdown": round(max_dd, 4),
        "total_return": round(total, 4),
    }


def run_sample(label: str, r: pd.Series, drop_years: list[int]):
    r_sub = r[~r.index.year.isin(drop_years)]
    print("=== " + label + "  (dropped years: " + str(drop_years) + ", N_days=" + str(len(r_sub)) + ") ===")
    series = {}
    for strat in ["buy_and_hold", "flat_q4_unconditional", "conditional"]:
        m = make_mask(r_sub, strat)
        series[strat] = r_sub * m
        s = perf(series[strat])
        print("  " + strat.ljust(26) + " ann {:+.2%}  vol {:.2%}  Sharpe {:+.3f}  maxDD {:.2%}  total {:+.1%}".format(
            s["ann_return"], s["ann_vol"], s["sharpe"], s["max_drawdown"], s["total_return"]))

    ar = {k: annual_simple_returns(v) for k, v in series.items()}
    print()
    for a, b in [("conditional", "buy_and_hold"), ("conditional", "flat_q4_unconditional"),
                 ("flat_q4_unconditional", "buy_and_hold")]:
        gap, p, k = bootstrap_gap_pvalue(ar[a], ar[b])
        print("  per-year gap {:28s} = {:+.2f}pp   p = {:.3f}   (N={})".format(
            a + " vs " + b, gap * 100, p, k))
    print()


if __name__ == "__main__":
    r = load_portfolio_returns("DryBulk")
    worst = [2008, 2015]
    best = [2013, 2020]

    run_sample("Full sample", r, [])
    run_sample("Trim worst two Q4s", r, worst)
    run_sample("Trim best two Q4s", r, best)
    run_sample("Symmetric trim", r, worst + best)
