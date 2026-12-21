# Event Alpha V7.2 Decision

Verdict: CONTINUE_RESEARCH

V7.1 reproduced exactly. The five measurement corrections are in place. No book meets every frozen gate. V8 may proceed.

## Corrected books

| Book | Entries | Net Sharpe | Excess Sharpe | Session CAGR | Calendar CAGR | Max DD | Avg cash | 1.5x Sharpe | Expectancy | Gates |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| V72_0 | 1133 | 1.078 | 0.814 | 9.74% | 9.73% | -13.06% | n/a | 0.959 | 2.25% | FAIL |
| V72_1 | 1133 | 1.446 | 1.003 | 7.90% | 7.89% | -6.47% | 23.18% | 1.323 | 2.29% | FAIL |
| V72_2 | 1133 | 1.522 | 1.079 | 8.34% | 8.32% | -6.36% | 23.18% | 1.399 | 2.29% | FAIL |
| V72_3 | 1133 | 1.377 | 1.000 | 8.85% | 8.83% | -9.77% | 12.34% | 1.274 | 2.25% | FAIL |
| V72_4 | 1133 | 1.182 | 0.918 | 10.78% | 10.76% | -12.42% | 52.76% | 1.060 | 2.25% | FAIL |

V72_2 conventional Sharpe remains above 1.50 after the day-count correction. Session CAGR is 8.34%, below 10%. Excess Sharpe is 1.079.

V72_4, the equity book with cash interest on genuine uninvested capital, is the only book with session CAGR above 10%. Its Sharpe is 1.182. Cash interest does not create a qualifying portfolio.

## Correction impacts

- Excess Sharpe is now deducted from the same risk-free series for every book. V7.1 had reported conventional Sharpe as excess Sharpe for zero-yield books.
- The funded-event ledger independently reproduced 1,133 equity entries for V72_0 through V72_4. The count was not an input.
- ACT/365-366 accrual reduced V72_2 Sharpe from 1.523 to 1.522 and CAGR from 8.34% to 8.34% at two decimals. Cash interest on the combined book was $7,708.
- Calendar CAGR is slightly below session CAGR on this calendar.
- Combined funded-event expectancy is now measurable: about 2.29% on initial attributed capital. ETF expectancy remains separate.

## Comparisons

- V72_1 versus V72_0: Sharpe +0.369, interval includes zero. CAGR is lower.
- V72_2 versus V72_4, identical cash assumptions: Sharpe +0.340, interval includes zero. CAGR is lower.
- V72_2 versus V72_1: cash interest raises Sharpe and CAGR. The paired interval excludes zero because the cash credit is a smooth addition, not new alpha.
- V72_3 versus V72_1: single risk layer lowers Sharpe and deepens drawdown.

## Gates

Strict frequency-band verdict: fail, because Sharpe or CAGR fails.
Minimum-frequency verdict: fail, for the same reason.

Shadow review is not justified.

## Production

V6, V7, V7.1, CCFA, production V1, AWS, shadow accounts and paper databases were not modified.
