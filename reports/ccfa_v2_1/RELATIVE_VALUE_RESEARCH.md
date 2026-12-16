# Phase 5 — Independent Relative-Value Tanker Pairs Research

Evaluates 10 tanker pairs using strictly causal 60-day rolling OLS log-price hedge ratios (`min_periods=45`), entry `|z| >= 2.0`, exit `|z| <= 0.5`, time stop `10` trading sessions, tiered transaction costs (`25–30 bps` one-way), and explicit `200 bps/yr` annualized short borrow cost.

## 1. Stationarity, Hedge-Ratio Stability & Structural Break Diagnostics

```
        pair         segment beta_mean beta_std beta_iqr beta_shift_h2_minus_h1 spread_vol_ratio_h2_h1 adf_pvalue half_life_sessions
  RV_FRO_DHT     Crude-Crude     1.246    0.355    0.454                 -0.218                  0.943      0.000             12.450
  RV_FRO_TNK     Crude-Crude     0.894    0.364    0.537                  0.221                  0.878      0.000              8.890
 RV_FRO_INSW     Crude-Crude     0.956    0.295    0.418                 -0.013                  0.956      0.000              6.497
  RV_DHT_TNK     Crude-Crude     0.640    0.295    0.309                  0.308                  0.978      0.000             10.605
 RV_DHT_INSW     Crude-Crude     0.669    0.258    0.282                  0.090                  1.046      0.000             10.871
 RV_TNK_INSW     Crude-Crude     0.912    0.308    0.457                 -0.261                  1.266      0.000              9.059
RV_STNG_TRMD Product-Product     0.801    0.267    0.323                 -0.022                  0.975      0.000              9.809
 RV_STNG_ASC Product-Product     0.888    0.322    0.529                  0.056                  1.075      0.000              5.555
 RV_TRMD_ASC Product-Product     0.875    0.370    0.482                  0.284                  0.975      0.000              6.904
 RV_FRO_STNG   Cross-Segment     0.941    0.477    0.549                  0.272                  0.827      0.000              7.303
```

## 2. Causal Spread Mean-Reversion Performance, Cost Stress & Randomized Control

```
        pair sharpe_gross sharpe_net sharpe_no_borrow sharpe_1_5x sharpe_2_0x max_drawdown completed_episodes entries_per_week avg_holding_sessions expectancy_bps random_p_value
  RV_FRO_DHT        1.014      0.241            0.276      -0.136      -0.495       -0.116             22.000            0.144                6.682         17.832          0.045
  RV_FRO_TNK        0.417      0.002            0.029      -0.201      -0.400       -0.099             17.000            0.111                9.059         -0.075          0.180
 RV_FRO_INSW        1.467      1.006            1.029       0.776       0.549       -0.053             17.000            0.111                7.059        119.175          0.000
  RV_DHT_TNK        0.025     -0.365           -0.339      -0.554      -0.737       -0.177             16.000            0.104               10.188        -60.625          0.400
 RV_DHT_INSW       -0.366     -0.707           -0.680      -0.870      -1.027       -0.255             14.000            0.091               10.571       -126.775          0.705
 RV_TNK_INSW       -0.747     -1.182           -1.146      -1.392      -1.596       -0.241             17.000            0.111               10.765       -150.618          0.965
RV_STNG_TRMD        1.154      0.581            0.610       0.294       0.010       -0.097             20.000            0.130                7.500         59.708          0.005
 RV_STNG_ASC        1.025      0.458            0.482       0.167      -0.122       -0.056             17.000            0.111                6.000         44.063          0.010
 RV_TRMD_ASC        1.175      0.730            0.750       0.506       0.283       -0.096             19.000            0.124                7.105        103.652          0.005
 RV_FRO_STNG        0.841      0.438            0.463       0.235       0.034       -0.117             19.000            0.124                8.263         57.919          0.045
```
