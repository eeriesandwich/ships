"""
Q4 -> following-Q1 mean-reversion test for Phase 5.

Pairs each year Y's Q4 total return with year (Y+1)'s Q1 total return.
Computes Pearson and Spearman correlation and prints the pair table.

Interpretation:
  - Negative correlation: overreaction. Worst Q4s followed by strongest Q1
    bounces. Consistent with the market selling too hard on anticipated
    Q1 freight weakness during Q4, then correcting.
  - Near-zero correlation: efficient discounting. Q4 carries a persistent
    discount for expected Q1 weakness; Q1 returns are independent of Q4,
    mean-zero around the already-discounted price.
  - Positive correlation: trend continuation. Weakness in Q4 continues
    into Q1 rather than mean-reverting. Would weaken both the industry
    narrative and the EMH-anticipation story.
"""
from __future__ import annotations
import sys
sys.path.insert(0, "scripts")
from strategy_backtest import load_portfolio_returns
import pandas as pd
import numpy as np
from scipy import stats
from pathlib import Path
from datetime import date

REPO = Path(".").resolve()


def quarterly_total(r_daily: pd.Series, months: list[int]) -> pd.Series:
    """Total simple return per calendar year for a given set of months."""
    sub = r_daily[r_daily.index.month.isin(months)]
    annual_log = sub.resample("YE").sum()
    return (np.exp(annual_log) - 1).rename(index=lambda d: d.year)


def run(lineage: str) -> pd.DataFrame:
    r = load_portfolio_returns(lineage)
    q4 = quarterly_total(r, [10, 11, 12])
    q1 = quarterly_total(r, [1, 2, 3])
    paired = pd.DataFrame({"q4_Y": q4, "q1_Yplus1": q1.shift(-1)}).dropna()
    paired.index.name = "year_Y"
    print("=== " + lineage + "  (N=" + str(len(paired)) + " year pairs) ===")
    print(paired.round(3).to_string())
    pear_r, pear_p = stats.pearsonr(paired["q4_Y"], paired["q1_Yplus1"])
    spear_r, spear_p = stats.spearmanr(paired["q4_Y"], paired["q1_Yplus1"])
    print("")
    print("Pearson  r = {:+.3f}   p = {:.3f}".format(pear_r, pear_p))
    print("Spearman r = {:+.3f}   p = {:.3f}".format(spear_r, spear_p))
    print("")
    paired["lineage"] = lineage
    return paired


if __name__ == "__main__":
    results = {}
    for lineage in ["DryBulk", "Tanker"]:
        results[lineage] = run(lineage)

    combined = pd.concat(results.values()).reset_index()
    out = REPO / "data" / "checks" / ("q4_q1_meanrevert_" + date.today().isoformat() + ".csv")
    out.parent.mkdir(exist_ok=True)
    combined.to_csv(out, index=False)
    print("Wrote " + str(out))
