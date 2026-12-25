# Execution audit

The frozen strategy remains EVENT_ALPHA_V9_0_FINAL. This patch repairs execution and accounting.

Corrected defects:

- Daily accounting no longer depends on pending orders.
- Interest is credited only after the interval has ended.
- Held securities receive explicit zero-weight exit targets.
- Realized and unrealized P&L use weighted-average cost.
- Forward equity targets exclude pre-activation events.
- Next-session targets are built from the last completed session, not by shifting the last observed execution weights.
- Failed data updates block new decisions.
- The process lock covers the full mutating daily path.
- Dry-run uses a temporary database copy.

The live account activation timestamp and $100,000 starting capital were preserved.
