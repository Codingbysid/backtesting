# Event Alpha V10 — Prospective Forward Validation Protocol

Status: **DOCUMENT ONLY — NO LIVE OR SHADOW ACCOUNT STARTED.**

1. **Data Prerequisites Prior to Any Forward Shadow:**
   - Replace `RESEARCH_ONLY` Yahoo Finance OHLCV caches with a licensed point-in-time equity & corporate-action feed (including delisting proceeds).
   - Continue using public-domain SEC EDGAR `submissions` + `companyfacts` with descriptive `SEC_USER_AGENT` and `<= 8 req/sec` rate limit.
2. **Frozen Parameters:**
   - Any candidate cleared for future shadow review must freeze exact signal formulas, `min_peers = 10`, `max_statement_age_days = 180`, holding periods (`S10=60`, `S11=40`, `S12=40`), execution delay (1 full completed XNYS session), costs (`15 bps`/side equity, `5 bps`/side ETF), and cash-yield haircut (`50 bps`).
3. **Evaluation Horizon & Stop Rules:**
   - Minimum 252 live forward trading sessions (~4 quarters of fresh filings) before any promotion review.
   - Halt immediately on any reconciliation gap `> $25`, leverage violation `> 100%`, or point-in-time timestamp inversion.
