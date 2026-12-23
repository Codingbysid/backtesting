# Event Alpha V11 — Final Decision Report

**Primary Verdict:** `REJECT`

- `U2` (full historical tradable universe with delisting returns): **`DATA_BLOCKED`** (`V11_3` marked `DATA_BLOCKED`).
- `U3` (expanded ex-post removed S&P 500 peer universe): Used strictly for peer distributions, never traded.
- All `2016–2026` metrics are retrospective.

## Peer Coverage Comparison
```
         variant  peer_issuers_total              sleeve    status  n_events  n_study_obs  excluded_min_peers  excluded_missing_raw  excluded_liq_or_stale  unique_issuers  median_peer_count
U0_peers (V11_0)                 121 S12_working_capital AVAILABLE       189          694                2223                  1371                     60              32                NaN
U3_peers (V11_1)                 224 S12_working_capital AVAILABLE       571         2541                 379                  1368                     60              68               15.0
```

## Strategy Comparison
```
    book             data_quality  funded_equity_events  entries_per_week  etf_episodes  net_sharpe  excess_sharpe  session_cagr  max_drawdown  annual_vol  avg_physical_cash  stress_1_5x_sr  stress_2_0x_sr  delay_1d_sr  event_expectancy  recent_2025_2026_sr  corr_v9_0  strict_pass  minimum_frequency_pass
V9_0_REF        SURVIVOR_UNIVERSE                1133.0          1.980769         104.0    1.521935       1.078528      0.083376     -0.063614    0.053570           0.231561        1.398791        1.275615     1.514433          0.022611             2.427221   1.000000        False                   False
V9_2_REF        SURVIVOR_UNIVERSE                1133.0          1.980769         104.0    1.482129       1.085366      0.090768     -0.072717    0.059838           0.324815        1.353006        1.223823     1.462690          0.022611             2.181414   0.925111        False                   False
   V11_0        SURVIVOR_UNIVERSE                 179.0          0.312937           0.0    0.955049       0.343281      0.036993     -0.060246    0.038828           0.801685        0.899758        0.844411     0.888423          0.020463             0.571693   0.149532        False                   False
   V11_1 EXPOST_U3_PEERS_U0_TRADE                 491.0          0.858392           0.0    0.621885       0.322317      0.047227     -0.116927    0.079270           0.553378        0.536647        0.451391     0.705337          0.017593             0.693549   0.343859        False                   False
   V11_2    PARTIAL_POINT_IN_TIME                 483.0          0.844406           0.0    0.644117       0.338705      0.048174     -0.117487    0.077753           0.551683        0.559354        0.474574     0.721211          0.017528             0.693549   0.345203        False                   False
   V11_4 EXPOST_U3_PEERS_U0_TRADE                1624.0          2.839161         104.0    1.483916       1.013115      0.076358     -0.063634    0.050453           0.296799        1.352131        1.220319     1.497972          0.021094             2.286064   0.955447        False                   False
   V11_5 EXPOST_U3_PEERS_U0_TRADE                1624.0          2.839161         104.0    1.406430       0.991090      0.081940     -0.073291    0.057169           0.371733        1.274239        1.141990     1.403779          0.021094             2.017701   0.867349        False                   False
   V11_3             DATA_BLOCKED                   NaN               NaN           NaN         NaN            NaN           NaN           NaN         NaN                NaN             NaN             NaN          NaN               NaN                  NaN        NaN        False                   False
```
