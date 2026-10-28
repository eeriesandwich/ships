"""
Strategy backtest for Phase 5 add-on.

Compares two trading rules on the Tanker and DryBulk lineages against an
ACWI benchmark.

Strategies:
  1. Industry-timed: long the equal-weighted lineage portfolio during the
     months the external seasonality narrative calls strong, flat (zero
     return, cash with no yield) otherwise.
       Tanker:  long Q4 (Oct, Nov, Dec), flat Q1-Q3.
                Rationale: traditional winter oil demand peak.
       DryBulk: long Jan-Sep, flat Q4.
                Rationale: external narrative says buy Dec/Jan to catch
                Q2 recovery, sell Sep/Oct at the peak.
  2. Buy-and-hold: long year-round. This is what the pre-registered null
     result implies as the honest position; if there is no credible
     seasonality, there is no reason to time.

Both strategies use the same underlying equal-weighted lineage portfolio
built from USD-converted log returns of the current constituent set,
filtered by SeriesWindows membership (same construction as the
event_study.py and mediator_test_v2.py scripts).

Metrics reported:
  - Annualized return (penalizes industry-timed for sitting in cash with
    no yield during flat months; a realistic cash yield would narrow but
    not reverse the ranking)
  - Annualized volatility
  - Sharpe (rf = 0, the fair risk-adjusted comparison)
  - Max drawdown
  - Total return over the shared window

Gap test:
  - Year-level paired bootstrap on (industry_timed - buy_and_hold) annual
    returns, 2000 resamples. Two-sided p-value for the hypothesis that
    the gap is zero.
"""

from __future__ import annotations
import pandas as pd
import numpy as np
from pathlib import Path
from datetime import date

REPO = Path(__file__).resolve().parents[1]
RNG = np.random.default_rng(20261028)
N_BOOT = 2000


def load_market_returns() -> pd.Series:
    df = pd.read_csv(REPO / "data" / "factors" / "ACWI.csv",
                     parse_dates=["Date"])
    df = df.set_index("Date").sort_index()
    return np.log(df["Adj Close"]).diff().dropna()


def load_fx(ticker: str) -> pd.Series | None:
    fx_file = REPO / "data" / "fx" / f"{ticker}.csv"
    if not fx_file.exists():
        return None
    df = pd.read_csv(fx_file, parse_dates=["Date"]).set_index("Date").sort_index()
    return df["Close"].ffill()


def load_portfolio_returns(lineage: str) -> pd.Series:
    """Equal-weighted daily log returns of the lineage's constituents in USD."""
    lineage_dir = REPO / "data" / "equity" / lineage.lower()
    windows = pd.read_csv(REPO / "data" / "series_windows.csv",
                          parse_dates=["ValidFrom", "ValidTo"])
    companies = pd.read_csv(REPO / "data" / "companies.csv")

    fx_map = {
        "EUR": load_fx("EURUSD=X"),
        "NOK": load_fx("NOKUSD=X"),
    }

    per_ticker = {}
    for csv in sorted(lineage_dir.glob("*.csv")):
        ticker = csv.stem
        df = pd.read_csv(csv, parse_dates=["Date"]).set_index("Date").sort_index()
        prices = df["Adj Close"].astype(float)

        listing_ccy = companies.loc[companies["Ticker"] == ticker, "ListingCurrency"]
        if len(listing_ccy) and listing_ccy.iloc[0] in fx_map and fx_map[listing_ccy.iloc[0]] is not None:
            fx = fx_map[listing_ccy.iloc[0]].reindex(prices.index).ffill()
            prices = prices * fx

        returns = np.log(prices).diff().dropna()

        w = windows[(windows["Ticker"] == ticker) &
                    (windows["WindowType"].isin(["Membership", "Load"]))]
        if len(w):
            lo = w["ValidFrom"].min() if w["ValidFrom"].notna().any() else returns.index.min()
            hi = w["ValidTo"].max() if w["ValidTo"].notna().any() else returns.index.max()
            returns = returns[(returns.index >= lo) & (returns.index <= hi)]

        per_ticker[ticker] = returns

    panel = pd.concat(per_ticker, axis=1)
    return panel.mean(axis=1, skipna=True).dropna()


def industry_mask(dates: pd.DatetimeIndex, lineage: str) -> pd.Series:
    """1 on days the external narrative says to be long, 0 otherwise."""
    months = dates.month
    if lineage == "Tanker":
        in_window = months.isin([10, 11, 12])
    elif lineage == "DryBulk":
        in_window = months.isin(range(1, 10))
    else:
        raise ValueError(lineage)
    return pd.Series(in_window.astype(float), index=dates)


def performance_summary(daily_log_returns: pd.Series) -> dict:
    r = daily_log_returns.dropna()
    n_days = len(r)
    years = n_days / 252.0
    cum = r.sum()
    total_return = np.exp(cum) - 1
    ann_return = (np.exp(cum / years) - 1) if years > 0 else np.nan
    ann_vol = r.std() * np.sqrt(252)
    sharpe = ann_return / ann_vol if ann_vol > 0 else np.nan

    wealth = np.exp(r.cumsum())
    running_peak = wealth.cummax()
    drawdown = wealth / running_peak - 1
    max_dd = drawdown.min()

    return {
        "n_days": n_days,
        "years": round(years, 2),
        "total_return": round(total_return, 4),
        "ann_return": round(ann_return, 4),
        "ann_vol": round(ann_vol, 4),
        "sharpe": round(sharpe, 3),
        "max_drawdown": round(max_dd, 4),
    }


def annual_simple_returns(daily_log_returns: pd.Series) -> pd.Series:
    annual = daily_log_returns.resample("YE").sum()
    return np.exp(annual) - 1


def bootstrap_gap_pvalue(ar_timed: pd.Series, ar_bh: pd.Series,
                         n: int = N_BOOT) -> tuple[float, float, int]:
    """Paired-year bootstrap for the mean annual-return gap.

    Returns (observed gap, two-sided p for H0 gap=0, N_years used).
    """
    paired = pd.concat([ar_timed, ar_bh], axis=1).dropna()
    paired.columns = ["timed", "bh"]
    diffs = (paired["timed"] - paired["bh"]).values
    k = len(diffs)
    if k < 3:
        return (float("nan"), float("nan"), k)
    observed = diffs.mean()
    centered = diffs - observed
    boots = np.full(n, np.nan)
    for i in range(n):
        sample = RNG.choice(centered, size=k, replace=True)
        boots[i] = sample.mean()
    p = float((np.abs(boots) >= abs(observed)).mean())
    return (float(observed), p, k)


def run_lineage(lineage: str, r_lineage: pd.Series) -> list:
    mask = industry_mask(r_lineage.index, lineage)
    timed = r_lineage * mask
    bh = r_lineage

    out = []
    for label, series in [("industry_timed", timed), ("buy_and_hold", bh)]:
        s = performance_summary(series)
        s["lineage"] = lineage
        s["strategy"] = label
        s["gap_bootstrap_p"] = None
        s["n_years_in_gap_test"] = None
        out.append(s)

    ar_t = annual_simple_returns(timed)
    ar_b = annual_simple_returns(bh)
    gap_point, gap_p, k = bootstrap_gap_pvalue(ar_t, ar_b)
    out.append({
        "lineage": lineage,
        "strategy": "gap_timed_minus_bh",
        "n_days": None,
        "years": None,
        "total_return": None,
        "ann_return": round(gap_point, 4),
        "ann_vol": None,
        "sharpe": None,
        "max_drawdown": None,
        "gap_bootstrap_p": round(gap_p, 3) if not np.isnan(gap_p) else None,
        "n_years_in_gap_test": k,
    })
    return out


def main():
    rows = []
    for lineage in ("Tanker", "DryBulk"):
        r = load_portfolio_returns(lineage)
        print(f"{lineage}: {len(r)} daily returns from "
              f"{r.index.min().date()} to {r.index.max().date()}")
        rows.extend(run_lineage(lineage, r))

    acwi = load_market_returns()
    bench = performance_summary(acwi)
    bench["lineage"] = "ACWI"
    bench["strategy"] = "buy_and_hold"
    bench["gap_bootstrap_p"] = None
    bench["n_years_in_gap_test"] = None
    rows.append(bench)

    df = pd.DataFrame(rows)
    cols = ["lineage", "strategy", "years", "ann_return", "ann_vol",
            "sharpe", "max_drawdown", "total_return",
            "gap_bootstrap_p", "n_years_in_gap_test"]
    df = df[cols + [c for c in df.columns if c not in cols]]

    out = REPO / "data" / "checks" / f"strategy_backtest_{date.today().isoformat()}.csv"
    out.parent.mkdir(exist_ok=True)
    df.to_csv(out, index=False)

    print(f"\nWrote {out}\n")
    print(df.to_string(index=False))


if __name__ == "__main__":
    main()
