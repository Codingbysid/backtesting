"""Primary KPI is a portfolio transition from flat. Sleeve counts are diagnostic."""
from pathlib import Path

import pandas as pd


def in_band(rate):
    return 2 <= rate <= 3


def verdict(performance, portfolio_rate):
    if not performance:
        return "REJECT"
    if in_band(portfolio_rate):
        return "SHADOW_TEST_TARGET_MET"
    return "SHADOW_LOW_FREQ" if portfolio_rate < 2 else "ABOVE_FREQUENCY_BAND"


def candidates(frame):
    return frame.loc[
        ~frame.Family.isin(["Control", "V2.2_exploratory", "V2.2_pair_diagnostic"])
        & frame.Strategy.ne("V1_production_noborrow")
    ]


def decision(frame):
    eligible = candidates(frame)
    rates = eligible.Genuine_Entries_Per_Week
    hit = rates.between(2, 3)
    passed = eligible.Recommendation.eq("SHADOW_TEST_TARGET_MET") & hit
    funded = eligible.Independent_Events_Per_Week.between(2, 3)
    low = eligible.Recommendation.eq("SHADOW_LOW_FREQ") & rates.lt(2)

    def names(mask):
        return ", ".join(eligible.loc[mask, "Strategy"]) or "None"

    lines = [
        "# CCFA research decision", "",
        "All rates include weeks with zero entries. A portfolio entry requires a transition from flat.",
        "Sleeve openings are a separate diagnostic. Overlapping signals need not be independent.", "",
        f"- Portfolios averaging 2–3 entries per week — {names(hit)}",
        f"- Portfolios meeting frequency and all performance gates — {names(passed)}",
        f"- Below target but passing performance gates — {names(low)}",
        f"- Books with 2–3 funded sleeve openings per week — {names(funded)}", "",
        "The gates require net Sharpe ≥ 1.40, drawdown magnitude ≤ 12%, positive expectancy, "
        "positive Sharpe at 1.5× costs and after removing the best three episodes, "
        "and at least 75% positive folds. Controls and hindsight selections are excluded.",
        "Retrospective research only. Keep forward configurations disabled.", "",
        "| Book | Entries/week | Funded/week | Zero weeks | Weeks with 2–3 entries | Net Sharpe | 1.5× | Max DD | Positive folds | Verdict |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---|",
    ]
    for r in eligible.sort_values("Genuine_Entries_Per_Week", ascending=False).itertuples():
        lines.append(f"| {r.Strategy} | {r.Genuine_Entries_Per_Week:.3f} | "
                     f"{r.Independent_Events_Per_Week:.3f} | {r.Pct_Zero_Trade_Weeks:.1%} | "
                     f"{r.Pct_Weeks_2_3_Trades:.1%} | {r.Net_Sharpe:.3f} | "
                     f"{r.Sharpe_1_5x_Costs:.3f} | {r.Maximum_Drawdown:.1%} | "
                     f"{r.Positive_Validation_Folds:.1%} | {r.Recommendation} |")
    return "\n".join(lines) + "\n"


def audit(folder, last_open=None):
    """Recreate weekly entry totals independently from historical episode rows."""
    folder = Path(folder)
    frame = pd.read_csv(folder / "STRATEGY_COMPARISON.csv").set_index("Strategy")
    ledger = pd.read_csv(folder / "TRADE_LEDGER.csv", parse_dates=["exec_date"])
    if ledger.event_id.duplicated().any() or not ledger.sleeve.isin(frame.index).all():
        raise ValueError("duplicate or unregistered episode")
    log = pd.read_csv(folder / "SELECTION_LOG.csv")
    saved = pd.read_csv(folder / "WEEKLY_COUNTS.csv")
    saved = saved[saved.Metric.eq("KPI1_portfolio_entries")].set_index("Strategy")
    end = pd.Timestamp(last_open if last_open is not None else log.decision_end.max()).to_period("W-FRI").end_time.normalize()
    weeks = pd.date_range(end=end, periods=int(saved.weeks.max()), freq="W-FRI")
    counts = pd.crosstab(ledger.exec_date.dt.to_period("W-FRI").dt.end_time.dt.normalize(), ledger.sleeve)
    counts = counts.reindex(index=weeks, columns=frame.index, fill_value=0)
    if counts.sum().sum() != len(ledger) or (counts.sum() != frame.Completed_Trades).any():
        raise ValueError("episode total mismatch")
    for actual, expected in [(counts.mean(), frame.Genuine_Entries_Per_Week),
                             (counts.eq(0).mean(), frame.Pct_Zero_Trade_Weeks),
                             (counts.isin([2, 3]).mean(), frame.Pct_Weeks_2_3_Trades)]:
        if (actual - expected).abs().max() > 1e-9:
            raise ValueError("entry distribution mismatch")
    counts.to_csv(folder / "PORTFOLIO_ENTRIES_BY_WEEK.csv", index_label="week_ending")
    return counts


if __name__ == "__main__":
    print(audit(Path("reports/ccfa_v3")).sum())
