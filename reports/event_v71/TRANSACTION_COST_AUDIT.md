# Transaction cost audit

## Legacy overlay

The published V7_D overlay charged 15 bps on equity allocation-weight changes and 5 bps on defensive allocation-weight changes. It applied those charges to sleeve returns that were already net of sleeve trading costs. It did not trade the underlying names.

That overlay is reproduced. It reduced uncosted V7_D Sharpe from 1.360 to 1.314.

## Full account

V71_4 charges each instrument once:

- equity event names: 15 bps per side
- TLT, IEF, GLD, DBC, UUP: 5 bps per side

On a $100,000 start, V71_4 paid $21,704.52 in fees. Equity names paid $15,410.47. Defensive ETFs paid $6,294.05.

The corrected Sharpe, 1.446, is higher than the published costed V7_D Sharpe, 1.314. That difference is not a pure cost-rate result. Warm-up, share accounting, allocation timing, and the change from sleeve-mix costs to underlying trades all move together.

The isolated statement that can be made: the published overlay is reproducible, and it is not the full economic cost of the combined holdings. Whether the overlay overstated or understated a particular day's cost depends on underlying turnover versus allocation-weight turnover. The corrected book does not add mix costs on top of already-costed sleeve returns.

## Stress

| Book | Base Sharpe | 1.5x | 2.0x | One-session delay |
|---|---:|---:|---:|---:|
| V71_0 | 1.078 | 0.959 | 0.840 | 1.068 |
| V71_1 | 1.314 | 1.181 | 1.049 | 1.318 |
| V71_4 | 1.446 | 1.323 | 1.200 | 1.439 |
| V71_5 | 1.523 | 1.400 | 1.277 | 1.516 |
| V71_6 | 1.377 | 1.274 | 1.171 | 1.368 |

V71_4 two-session delay Sharpe is 1.340. Stress paths were resimulated. They were not produced by multiplying old returns.
