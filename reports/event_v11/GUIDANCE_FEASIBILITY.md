# Event Alpha V11 — SEC 8-K Item 2.02 Guidance Extraction Feasibility

Deterministic HTML/regex schema test only. **Zero stock returns calculated.** Zero LLM extraction used.

| Metric | Count |
|---|---:|
| Representative 8-K filings attempted | `20` |
| Filing index JSONs retrieved | `20` |
| Exhibit 99.1 / press release HTML found | `19` |
| Mentions guidance/outlook/expectations | `18` |
| Regex-extractable revenue range | `5` |
| Regex-extractable diluted EPS range | `8` |
| Guidance withdrawal/suspension language | `0` |
| Retrieval/parse errors | `0` |

## Assessment & Ambiguities

- Exhibit 99.1 HTML is reliably discoverable via SEC EDGAR Archives `index.json` with exact acceptance timestamps preserved from `submissions`.
- Deterministic regex extracts ballpark numeric ranges, **but** production-grade guidance alpha requires careful normalization for: GAAP vs Non-GAAP EPS, fiscal-year vs next-quarter alignment, constant-currency qualifiers, tables/footnotes, and multi-period revisions.
- Recommendation: Treat SEC guidance extraction as a feasible **future** research track only after resolving universe/survivorship limits.
