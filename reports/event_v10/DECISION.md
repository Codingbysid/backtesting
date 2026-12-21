# Event Alpha V10 — Final Decision Report

**Primary Verdict:** `REJECT`

- V9 Baseline Reconciliation: `PASS`
- Full Historical Universe (`U2`): `DATA_BLOCKED`
- SEC `companyfacts` Downloaded: `121/121`
- Unique 10-K/10-Q/A Filings Processed (`2013–2026`): `6746`
- Issuers Normalized: `121`
- **Retrospective Disclosure:** All 2016–2026 metrics are retrospective on a survivor equity universe (`U0`). Market OHLCV caches (`yfinance`) and Wikipedia constituent lists are classified `RESEARCH_ONLY`. MSU WRDS was excluded.

## Frozen Candidate Matrix Comparison
```
  book      data_quality  funded_equity_events  entries_per_week  etf_episodes  net_sharpe  excess_sharpe  session_cagr  max_drawdown  annual_vol  avg_physical_cash  stress_1_5x_sr  stress_2_0x_sr  delay_1d_sr  event_expectancy  recent_2025_2026_sr  strict_pass  minimum_frequency_pass
 V10_0 SURVIVOR_UNIVERSE                  1133          1.980769           104    1.521935       1.078528      0.083376     -0.063614    0.053570           0.231561        1.398791        1.275615     1.514433          0.022850             2.427221        False                   False
 V10_1 SURVIVOR_UNIVERSE                  1133          1.980769             0    1.181846       0.918341      0.107769     -0.124233    0.090050           0.527573        1.060328        0.938736     1.172565          0.022403             1.602549        False                   False
 V10_2 SURVIVOR_UNIVERSE                  1133          1.980769           104    1.482129       1.085366      0.090768     -0.072717    0.059838           0.324815        1.353006        1.223823     1.462690          0.022488             2.181414        False                   False
 V10_3 SURVIVOR_UNIVERSE                   456          0.797203             0    0.769144       0.483135      0.062290     -0.125675    0.083064           0.445404        0.686270        0.603403     0.762108          0.028281             0.530790        False                   False
 V10_4 SURVIVOR_UNIVERSE                   372          0.650350             0    0.824645       0.468671      0.054173     -0.119033    0.066680           0.632491        0.753625        0.682550     0.896458          0.016384             1.001900        False                   False
 V10_5 SURVIVOR_UNIVERSE                   179          0.312937             0    0.955049       0.343281      0.036993     -0.060246    0.038828           0.801685        0.899758        0.844411     0.888423          0.020463             0.571693        False                   False
 V10_6 SURVIVOR_UNIVERSE                  1589          2.777972           104    1.502479       1.042271      0.079208     -0.066746    0.051630           0.275451        1.373351        1.244199     1.488866          0.024238             2.175371        False                   False
 V10_7 SURVIVOR_UNIVERSE                  1505          2.631119           104    1.567985       1.078582      0.077768     -0.066744    0.048522           0.312335        1.438855        1.309682     1.575895          0.021072             2.362839        False                   False
 V10_8 SURVIVOR_UNIVERSE                  1312          2.293706           104    1.623568       1.091749      0.074141     -0.058067    0.044673           0.345798        1.494964        1.366314     1.601389          0.022318             2.335691        False                   False
 V10_9 SURVIVOR_UNIVERSE                  1589          2.777972           104    1.418146       1.012037      0.084602     -0.077241    0.058483           0.350801        1.288552        1.158919     1.394466          0.024238             1.929242        False                   False
V10_10 SURVIVOR_UNIVERSE                  1505          2.631119           104    1.486122       1.054226      0.083457     -0.073810    0.054962           0.387175        1.355640        1.225098     1.479263          0.021072             2.084292        False                   False
V10_11 SURVIVOR_UNIVERSE                  1312          2.293706           104    1.558645       1.085470      0.079987     -0.065204    0.050185           0.420516        1.426159        1.293600     1.522668          0.022318             2.082202        False                   False
V10_12 SURVIVOR_UNIVERSE                  2140          3.741259           104    1.589429       1.068924      0.074107     -0.063168    0.045640           0.350279        1.457376        1.325295     1.581479          0.022557             2.232065        False                   False
V10_13 SURVIVOR_UNIVERSE                  2140          3.741259           104    1.492917       1.034946      0.079021     -0.070497    0.051852           0.415791        1.361272        1.229583     1.472414          0.022557             1.971612        False                   False
```

## Event Study Summary (Primary Horizons: S10=60, S11=40, S12=40)
```
sleeve status  horizon  is_primary subset  n_obs  unique_issuers  gross_mean_bps  net_mean_bps  net_median_bps  net_clustered_se_bps  net_t_clustered  win_rate_pct  vs_spy_bps  vs_spy_t_clustered  vs_sector_bps      p05_bps     p95_bps  neg_spy_net_bps  positive_years  total_years
   S10     OK       60        True  top20   1019              86      364.346468    334.346468      224.032612             49.841600         6.708181     57.212954  -15.163850           -0.326631      51.393998 -1827.530201 2641.375681      -339.453668               9           11
   S11     OK       40        True  top20    402              42      197.226743    167.226743      156.799007             57.835845         2.891403     58.955224   17.477334            0.300760      12.216116 -1506.401696 1788.941197      -357.470925              10           11
   S12     OK       40        True  top20    183              27      227.407084    197.407084      223.522789             63.864760         3.091017     65.573770   11.251696            0.175543      69.535203 -1156.240519 1455.929802      -200.373106              10           11
```

## U1 Date-Added Sensitivity (Partial Point-in-Time)
```
  book  net_sharpe  excess_sharpe  session_cagr  max_drawdown  entries_per_week  strict_pass
 V10_0    1.435563       0.990186      0.078002     -0.063614          1.951049        False
 V10_1    1.057452       0.791660      0.094595     -0.113441          1.951049        False
 V10_2    1.369725       0.969860      0.082775     -0.072472          1.951049        False
 V10_3    0.666812       0.379718      0.053099     -0.132546          0.797203        False
 V10_4    0.828482       0.471490      0.054290     -0.119033          0.646853        False
 V10_5    0.955049       0.343281      0.036993     -0.060246          0.312937        False
 V10_6    1.397484       0.935215      0.073021     -0.069303          2.748252        False
 V10_7    1.491766       1.000716      0.073523     -0.066744          2.597902        False
 V10_8    1.540084       1.006389      0.069873     -0.058067          2.263986        False
 V10_9    1.297292       0.888357      0.076404     -0.080777          2.748252        False
V10_10    1.387312       0.952715      0.077082     -0.073810          2.597902        False
V10_11    1.450635       0.974273      0.073624     -0.065204          2.263986        False
V10_12    1.499482       0.977208      0.069449     -0.063502          3.708042        False
V10_13    1.385828       0.925064      0.072578     -0.073637          3.708042        False
```

Nothing was pushed, merged, deployed, or activated for live/shadow trading.
