# V8.1 test results

Full repository suite after the V8.1 correction: 203 passed, 1 skipped.

The skipped test is the V9 protocol check. That protocol is frozen only after this correction is committed.

V81_0, V81_1 and V81_2 reproduced the stored V72_4, V72_2 and V72_1 daily paths exactly. V8_7 and V8_7_CASH Sharpe reproduced with a gap of 0.

Physical sleeve reconciliation and event-ledger reconciliation both closed to numerical tolerance.
