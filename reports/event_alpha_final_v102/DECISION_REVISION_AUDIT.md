# Decision revision audit

The blocked-order collision was confirmed on a disposable copy of the live account.

The original decision ID `959118c21177938f914648b7018cd9696859d0b77a32630f0f8fca1efc4391b1` was reproduced from the same decision session, execution session, and configuration hash. `INSERT OR IGNORE` left the order count at 2 and the pending count at 0.

Versioned replacement on the disposable copy:

- Original DBC and UUP orders remained `BLOCKED_AUDIT`.
- Replacement decision revision 2 received new IDs.
- Corrected nonzero targets were DBC `0.14177483013347253` and UUP `0.4505935976388791`.
- A second identical refresh was idempotent.
- No fills were created.

The genuine paper account was not refreshed because full-pipeline parity failed.
