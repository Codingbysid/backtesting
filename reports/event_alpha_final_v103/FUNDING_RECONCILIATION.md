# Funding reconciliation

Generated events matched: 2443 research events and 2443 independently generated events.

Before the fix, funded identities differed by one lot:

| Ticker | Sleeve | Signal | Entry | Canonical | Forward |
|---|---|---|---|---|---|
| TMO | S4_mom_pullback_20d | 2026-12-11 | 2026-12-14 | not funded | funded at 0.083333, exit planned 2027-01-13 |

The research calendar ends on 2026-12-14. The overlapping-event simulator does not enter a lot on the final bar. Forward planning extended the calendar by 62 sessions and forward-filled prices, so the final historical session was no longer the final bar.

The 252-session replay window ends on 2026-12-11, so this extra lot did not change window equity weights. It was still a funded-identity mismatch.

After planning on the observed calendar only, funded identities match: 1133 canonical lots and 1133 forward lots. No hardcoded event IDs were used.
