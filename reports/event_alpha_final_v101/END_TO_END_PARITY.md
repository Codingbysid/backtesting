# End-to-end parity

Matched-state replay covered 252 historical sessions. Targets were rebuilt from events, then settled through SQLite on a disposable database. Maximum cash gap versus the canonical V9_0 path was 0.0000000001, within the $0.01 tolerance.

Fresh-account cold start produced no historical equity exposure and no copied positions.

The real forward database was not used for historical replay.
