# Institutional Zero-Lookahead Backtesting Framework

A clean, strategy-agnostic Python backtesting library engineered to prevent look-ahead bias, close-to-close execution leakage, and multiple-testing overfitting.

## Repository Architecture

```text
backtesting/
├── README.md
├── requirements.txt
├── .gitignore
├── main.py                      # End-to-end CLI demo (ExampleSMACrossoverStrategy)
├── src/
│   ├── __init__.py
│   ├── config.py                # Immutable BacktestConfig dataclass
│   ├── strategy.py              # Abstract BaseStrategy interface + reference SMA strategy
│   ├── data/
│   │   ├── __init__.py
│   │   └── market_data.py       # yfinance loader & strict Next-Open return alignment
│   └── backtest/
│       ├── __init__.py
│       ├── engine.py            # Vectorized BacktestEngine (continuous [-1, 1], costs, MC test)
│       ├── diagnostics.py       # Purged Walk-Forward CV, Deflated Sharpe Ratio, Deployment Gates
│       └── tearsheet.py         # 4-panel interactive Plotly HTML tearsheet
└── tests/
    └── test_no_lookahead.py     # Mathematical causality & zero-leakage pytest suite
```

## Quickstart

Install dependencies and run the causality test suite and example backtest:

```bash
pip install -r requirements.txt
pytest -v
python3 main.py
```

## Implementing a Custom Strategy (`BaseStrategy`)

Subclass `BaseStrategy` in ~20 lines and implement `generate_weights(prices) -> pd.DataFrame`. Weights computed at bar $t$ must depend strictly on `prices.loc[:t]` and execute at **bar $t+1$'s Open**:

```python
import pandas as pd
from src.strategy import BaseStrategy


class CrossSectionalMomentum(BaseStrategy):
    name = "CrossSectionalMomentum_12W"

    def __init__(self, lookback: int = 12):
        self.lookback = lookback

    def generate_weights(self, prices: pd.DataFrame) -> pd.DataFrame:
        mom = prices.pct_change(self.lookback)
        ranks = mom.rank(axis=1, pct=True)
        # Dollar-neutral L/S: long top third, short bottom third
        raw = pd.DataFrame(0.0, index=prices.index, columns=prices.columns)
        raw[ranks >= 0.67] = 1.0
        raw[ranks <= 0.33] = -1.0
        gross = raw.abs().sum(axis=1).replace(0.0, 1.0)
        return raw.div(gross, axis=0).dropna()
```

## Anti-Overfitting & Zero-Lookahead Guardrails

1. **Strict Next-Open Execution (`fetch_next_open_returns`):** Signals observed at bar $t$'s close enter at the Open of the first trading day strictly after bar $t$ and exit at the Open of the first trading day strictly after bar $t+1$.
2. **Mathematical Causality Suite (`tests/test_no_lookahead.py`):**
   - **Future-Shock Invariance:** Mutating prices strictly after `t` causes zero change in weights or returns at `<= t`.
   - **Truncation Invariance:** Running `generate_weights` on `prices.loc[:t]` matches the full sample up to `t`.
   - **Next-Open Oracle Trap:** An intra-bar `+50%` jump prior to bar `t`'s decision close captures `0%`; entry occurs strictly at the following Open.
   - **IS/OOS Isolation:** Corrupting Out-of-Sample returns produces zero change in In-Sample metrics.
3. **Purged Walk-Forward Cross-Validation (`OverfittingDiagnostics.purged_walk_forward_cv`):** Slices raw price history per fold at `test_end` and enforces configurable `purge_bars` before and `embargo_bars` after each test fold.
4. **Deflated Sharpe Ratio & Monte Carlo Permutation Test:** Penalizes observed Sharpe ratios for skewness, Pearson kurtosis, and number of trials (Bailey & López de Prado, 2014), paired with a 1,000-trial empirical permutation p-value.
5. **Institutional Deployment Gates:**
   - `OOS Sharpe > 0.50`
   - `Monte Carlo p <= 0.05`
   - `Deflated Sharpe Ratio >= 0.95`
   - `Purged Walk-Forward Positive Folds >= 75%`
