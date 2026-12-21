# Test results

Targeted suite:

```
python -m pytest -q tests/event_alpha_v71
40 passed
```

Full repository suite:

```
python -m pytest -q
146 passed
```

No existing test was weakened. The V7.1 suite covers causality, accounting, metrics, bootstrap reproducibility, frequency including zero weeks, and production-file protection.
