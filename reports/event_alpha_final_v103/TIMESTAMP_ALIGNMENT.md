# Timestamp alignment

Canonical `src/event_alpha_v81/account.py` labels each interval as follows:

- `nav_start` is the pre-trade NAV at the session open.
- `cash` is post-trade cash before that interval's interest.
- `fees` are the session's rebalance fees.
- `interest` is credited over the interval from this session to the next open.
- `nav` is the next-open valuation after that interest.

The previous full-pipeline comparison mixed those timestamps. After settling session `t+1`, it compared the forward cash at `t+1` with canonical cash at `t+1`, which is the correct cash timestamp. It compared the latest forward closing NAV, which is the pre-trade next-open mark of session `t`, with canonical `nav` at `t+1`. That NAV comparison was one interval late.

The replay also initialized post-trade holdings and post-trade cash at the window start, then left `last_settled_session` empty. The first execution therefore skipped interest from the start session to the first execution open.

The comparison now uses:

- post-trade cash at the execution session
- fees charged at the execution session
- interest for the interval that ends at the execution open
- canonical next-open NAV of the prior labeled interval

Accounting itself was not changed to hide the earlier comparison. After the ETF correction and the timestamp bridge, the 252-session cash, NAV, fee, and interest gaps are within $0.01.
