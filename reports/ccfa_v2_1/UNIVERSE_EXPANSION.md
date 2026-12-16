# Phase 4 — Tanker Universe Expansion Research

## 1. Universe Audit, Liquidity, Corporate Actions & Survivorship Bias

- **Survivorship bias disclosure**: This 8-ticker universe examines surviving listed tanker equities over `2023-09-01` to `2026-12-14` (`auto_adjust=True` adjusted for dividends/splits). Historical tanker peers that merged, delisted, or restructured (e.g., `EURN -> CMBT`, `NNA`, `DSSI`) are absent, introducing survivorship bias if extrapolated beyond the current listed cohort.
- **Transaction cost schedule**: `USO = 5 bps`; `ADV >= $20M = 25 bps`; `$5M <= ADV < $20M = 30 bps`; `ADV < $5M = 40 bps` (one-way).

```
ticker                        segment start_date   end_date n_sessions  adv_M cost_bps_oneway n_dividends n_splits eligible          short_availability
   FRO Crude/Mixed (VLCC/Suezmax/LR2) 2023-09-01 2026-12-14     824.00  44.84           25.00       12.00     0.00     1.00              Easy to locate
  STNG               Product (MR/LR2) 2023-09-01 2026-12-14     824.00  51.18           25.00       12.00     0.00     1.00              Easy to locate
   DHT         Crude (VLCC pure play) 2023-09-01 2026-12-14     824.00  18.22           30.00       11.00     0.00     1.00               Moderate/Easy
   TNK        Crude (Suezmax/Aframax) 2023-09-01 2026-12-14     824.00  21.24           25.00       12.00     0.00     1.00                    Moderate
  INSW                Crude & Product 2023-09-01 2026-12-14     824.00  22.20           25.00       14.00     0.00     1.00                    Moderate
   ASC          Product/Chemical (MR) 2023-09-01 2026-12-14     824.00   7.61           30.00       12.00     0.00     1.00  Small-cap / tighter locate
  TRMD       Product (MR/LR, FPI/ADR) 2023-09-01 2026-12-14     824.00  14.70           30.00       13.00     0.00     1.00 Moderate / dividend caveats
   USO  WTI Crude Oil ETF (Benchmark) 2023-09-01 2026-12-14     824.00 333.85            5.00        0.00     0.00     1.00           Easy / ETF borrow
```

## 2. Independent Headline Fade Test per Tanker (`Long Tanker +0.50 / Short USO -0.50`, Hold = 5)

```
ticker news_thresh cost_bps_oneway n_nonov_events event_mean_net_pct event_hit_rate sharpe_net max_drawdown expectancy_bps
   FRO       2.000          25.000         19.000              1.686          0.842      1.455       -0.108        179.396
  STNG       2.000          25.000         19.000              0.523          0.684      0.450       -0.119         58.362
   DHT       2.000          30.000         19.000              1.713          0.684      1.590       -0.046        182.170
   TNK       2.000          25.000         19.000              0.969          0.632      0.966       -0.053        104.346
  INSW       2.000          25.000         19.000              1.243          0.737      1.170       -0.081        134.089
   ASC       2.000          30.000         19.000              0.497          0.684      0.446       -0.113         56.484
  TRMD       2.000          30.000         19.000              0.580          0.684      0.521       -0.114         65.154
   FRO       1.500          25.000         29.000              1.269          0.724      1.209       -0.118        142.275
  STNG       1.500          25.000         29.000              0.270          0.586      0.301       -0.129         33.077
   DHT       1.500          30.000         29.000              1.233          0.586      1.310       -0.097        138.327
   TNK       1.500          25.000         29.000              0.678          0.552      0.778       -0.097         76.574
  INSW       1.500          25.000         29.000              0.919          0.724      0.999       -0.092        104.330
   ASC       1.500          30.000         29.000              0.498          0.621      0.553       -0.096         58.575
  TRMD       1.500          30.000         29.000              0.528          0.621      0.573       -0.115         61.192
```

## 3. Full-Sample Pairwise Return Correlation (Next-Open Returns)

```
        FRO   STNG    DHT    TNK   INSW    ASC   TRMD    USO
FRO   1.000  0.721  0.834  0.777  0.765  0.657  0.720  0.227
STNG  0.721  1.000  0.709  0.764  0.766  0.744  0.693  0.275
DHT   0.834  0.709  1.000  0.799  0.789  0.661  0.683  0.226
TNK   0.777  0.764  0.799  1.000  0.816  0.763  0.689  0.227
INSW  0.765  0.766  0.789  0.816  1.000  0.767  0.720  0.252
ASC   0.657  0.744  0.661  0.763  0.767  1.000  0.696  0.263
TRMD  0.720  0.693  0.683  0.689  0.720  0.696  1.000  0.214
USO   0.227  0.275  0.226  0.227  0.252  0.263  0.214  1.000
```

## 4. Conditional Pairwise Correlation During Headline Events (`news_z >= 1.5`)

```
        FRO   STNG    DHT    TNK   INSW    ASC   TRMD    USO
FRO   1.000  0.711  0.821  0.787  0.822  0.649  0.793  0.420
STNG  0.711  1.000  0.672  0.821  0.850  0.781  0.755  0.355
DHT   0.821  0.672  1.000  0.772  0.796  0.618  0.685  0.383
TNK   0.787  0.821  0.772  1.000  0.880  0.820  0.764  0.466
INSW  0.822  0.850  0.796  0.880  1.000  0.851  0.814  0.371
ASC   0.649  0.781  0.618  0.820  0.851  1.000  0.751  0.280
TRMD  0.793  0.755  0.685  0.764  0.814  0.751  1.000  0.340
USO   0.420  0.355  0.383  0.466  0.371  0.280  0.340  1.000
```

## 5. Portfolio Contribution & Marginal Risk (Same Headline = 1 Independent Economic Event)

```
            portfolio n_tankers independent_economic_events sharpe_net incremental_net_sharpe  cagr max_drawdown expectancy_bps
    FRO_only_baseline     1.000                      18.000      1.455                  0.000 0.112       -0.108        179.396
Crude_tanker_basket_4     4.000                      18.000      1.428                 -0.027 0.094       -0.066        150.237
  All_tanker_basket_7     7.000                      18.000      1.055                 -0.400 0.068       -0.083        111.522
```

### Marginal Risk Contribution (Equal-Weight 7-Tanker Fade Books)

```
ticker equal_weight marginal_risk_contrib pct_risk_contrib
   FRO       0.1429                0.0644           0.1426
  STNG       0.1429                0.0710           0.1573
   DHT       0.1429                0.0576           0.1276
   TNK       0.1429                0.0607           0.1345
  INSW       0.1429                0.0661           0.1464
   ASC       0.1429                0.0642           0.1422
  TRMD       0.1429                0.0674           0.1493
```
