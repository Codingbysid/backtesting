"""Deterministic development-only diagnostic sample."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pandas as pd

SEED = 1212026
ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "outputs" / "event_v124"
V122 = ROOT / "outputs" / "event_v122" / "predictions.parquet"
V123 = ROOT / "outputs" / "event_v123" / "predictions.parquet"
OPP = ROOT / "outputs" / "event_v123" / "document_opportunity.csv"
AUDIT = OUT / "regression_audit.csv"
MANIFEST = ROOT / "outputs" / "event_v12" / "document_manifest.parquet"

COMPANY = {
    "AMT": "American Tower",
    "CHTR": "Charter Communications",
    "DVN": "Devon Energy",
    "EMR": "Emerson Electric",
    "HD": "The Home Depot",
    "INTC": "Intel",
    "ORCL": "Oracle",
    "UNH": "UnitedHealth Group",
    "WMT": "Walmart",
}


def stable_order(value):
    return hashlib.sha256(f"{SEED}:{value}".encode()).hexdigest()


def diversified_sample(rows, limit, used_evidence=None, issuer_counts=None):
    seen = set(used_evidence) if used_evidence is not None else set()
    counts = dict(issuer_counts) if issuer_counts is not None else {}
    chosen = []
    remaining = [row for row in rows if row["evidence_id"] not in seen and row["partition"] == "development"]
    while remaining and len(chosen) < limit:
        remaining.sort(key=lambda row: (counts.get(row["issuer_id"], 0), stable_order(row["evidence_id"])))
        row = remaining.pop(0)
        if row["evidence_id"] in seen:
            continue
        chosen.append(row)
        seen.add(row["evidence_id"])
        issuer = row["issuer_id"]
        counts[issuer] = counts.get(issuer, 0) + 1
    return chosen


def select_pairs(pairs, limit, used_evidence=None, issuer_counts=None):
    seen = set(used_evidence) if used_evidence is not None else set()
    counts = dict(issuer_counts) if issuer_counts is not None else {}
    chosen = []
    remaining = []
    for left, right in pairs:
        if left["partition"] != "development" or right["partition"] != "development":
            continue
        if left["evidence_id"] in seen or right["evidence_id"] in seen:
            continue
        if left["accession_number"] == right["accession_number"]:
            continue
        remaining.append((left, right))
    while remaining and len(chosen) < limit:
        remaining.sort(
            key=lambda pair: (
                counts.get(pair[0]["issuer_id"], 0),
                stable_order(pair[0]["evidence_id"] + "|" + pair[1]["evidence_id"]),
            )
        )
        left, right = remaining.pop(0)
        if left["evidence_id"] in seen or right["evidence_id"] in seen:
            continue
        chosen.append((left, right))
        seen.add(left["evidence_id"])
        seen.add(right["evidence_id"])
        issuer = left["issuer_id"]
        counts[issuer] = counts.get(issuer, 0) + 2
    return chosen


def _text(value):
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return ""
    return str(value).strip()


def _card_from_prediction(row, document_sha256=None):
    ticker = _text(row.get("ticker"))
    return {
        "evidence_id": _text(row.get("evidence_id")),
        "issuer_id": _text(row.get("issuer_id")),
        "ticker": ticker,
        "company_name": COMPANY.get(ticker, ticker or _text(row.get("issuer_id"))),
        "cik": _text(row.get("cik")),
        "accession_number": _text(row.get("accession_number")),
        "acceptance_timestamp": _text(row.get("acceptance_timestamp") or row.get("acceptance_utc")),
        "document_sha256": _text(document_sha256 or row.get("document_sha256")),
        "source_locator": _text(row.get("source_locator")),
        "sec_link": _text(row.get("sec_link")),
        "partition": _text(row.get("partition")),
    }


def _document_card(row):
    digest = _text(row.get("document_sha256") or row.get("source_hash"))
    ticker = _text(row.get("ticker"))
    accession = _text(row.get("accession_number"))
    return {
        "evidence_id": f"DOC:{accession}:{digest}",
        "issuer_id": _text(row.get("issuer_id")),
        "ticker": ticker,
        "company_name": COMPANY.get(ticker, ticker or _text(row.get("issuer_id"))),
        "cik": _text(row.get("cik")),
        "accession_number": accession,
        "acceptance_timestamp": _text(row.get("acceptance_utc") or row.get("acceptance_timestamp")),
        "document_sha256": digest,
        "source_locator": "document",
        "sec_link": _text(row.get("sec_link")),
        "partition": _text(row.get("partition")),
    }


def _private_from_prediction(row, group, reason):
    return {
        "evidence_id": _text(row.get("evidence_id")),
        "prediction_id": _text(row.get("prediction_id")),
        "issuer_id": _text(row.get("issuer_id")),
        "accession_number": _text(row.get("accession_number")),
        "metric": _text(row.get("metric")),
        "classification": _text(row.get("classification")),
        "guidance_low": None if pd.isna(row.get("guidance_low")) else row.get("guidance_low"),
        "guidance_high": None if pd.isna(row.get("guidance_high")) else row.get("guidance_high"),
        "currency": _text(row.get("currency")),
        "unit": _text(row.get("unit")),
        "fiscal_year": None if pd.isna(row.get("fiscal_year")) else row.get("fiscal_year"),
        "period_end": _text(row.get("period_end")),
        "accounting_basis": _text(row.get("accounting_basis")),
        "per_share_basis": _text(row.get("per_share_basis")),
        "reporting_scope": _text(row.get("reporting_scope")),
        "guidance_role": _text(row.get("guidance_role")),
        "ambiguity_reason": _text(row.get("ambiguity_reason")),
        "source_locator": _text(row.get("source_locator")),
        "document_sha256": _text(row.get("document_sha256")),
        "partition": _text(row.get("partition")),
        "parser_version": _text(row.get("parser_version")),
        "sampling_group": group,
        "sampling_reason": reason,
    }


def _best_prediction(frame, accession, metric=None):
    hit = frame.loc[frame["accession_number"].astype(str).eq(str(accession)) & frame["partition"].eq("development")]
    if metric:
        metric_hit = hit.loc[hit["metric"].eq(metric)]
        if not metric_hit.empty:
            hit = metric_hit
    if hit.empty:
        return None
    rank = {
        "ACCEPTED_ANNUAL_FORECAST": 0,
        "REJECTED_CONFLICT": 1,
        "AMBIGUOUS_GUIDANCE": 2,
        "REJECTED_DUPLICATE": 3,
        "RECONCILIATION_ONLY": 4,
    }
    hit = hit.copy()
    hit["_rank"] = hit["classification"].map(lambda value: rank.get(str(value), 9))
    hit = hit.sort_values(["_rank", "source_locator"])
    return hit.iloc[0].to_dict()


def _queue_hash(queue):
    public = []
    for item in queue:
        public.append({key: item[key] for key in sorted(item) if key != "queue_hash"})
    encoded = json.dumps(public, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode()).hexdigest()


def build_sample():
    OUT.mkdir(parents=True, exist_ok=True)
    missing = [str(path) for path in (V122, V123, OPP, MANIFEST) if not path.is_file()]
    if missing:
        return {"status": "DATA_BLOCKED", "missing": missing}

    v122 = pd.read_parquet(V122)
    v123 = pd.read_parquet(V123)
    opp = pd.read_csv(OPP)
    manifest = pd.read_parquet(MANIFEST)
    hashes = {
        str(row.accession_number): str(row.source_hash)
        for row in manifest.loc[manifest["status"].eq("VERIFIED_EX99_1")].itertuples(index=False)
    }
    tickers = {
        str(row.issuer_id): str(row.ticker)
        for row in manifest.drop_duplicates("issuer_id").itertuples(index=False)
    }
    opp = opp.copy()
    opp["document_sha256"] = opp["accession_number"].astype(str).map(hashes)
    opp["ticker"] = opp.apply(lambda row: _text(row["ticker"]) or tickers.get(str(row["issuer_id"]), ""), axis=1)
    dev_opp = opp.loc[opp["partition"].eq("development")].copy()
    v123_dev = v123.loc[v123["partition"].eq("development")].copy()

    used_evidence = set()
    used_accessions = set()
    issuer_counts = {}
    selected = []
    private = []
    manifest_rows = []

    def take(card, pred, group, reason):
        if card["partition"] != "development":
            return False
        if card["evidence_id"] in used_evidence:
            return False
        selected.append(card)
        used_evidence.add(card["evidence_id"])
        used_accessions.add(card["accession_number"])
        issuer_counts[card["issuer_id"]] = issuer_counts.get(card["issuer_id"], 0) + 1
        if pred is None:
            private.append({
                "evidence_id": card["evidence_id"],
                "prediction_id": "",
                "issuer_id": card["issuer_id"],
                "accession_number": card["accession_number"],
                "metric": "",
                "classification": "NO_PARSER_EMISSION",
                "guidance_low": None,
                "guidance_high": None,
                "currency": "",
                "unit": "",
                "fiscal_year": None,
                "period_end": "",
                "accounting_basis": "",
                "per_share_basis": "",
                "reporting_scope": "",
                "guidance_role": "",
                "ambiguity_reason": "",
                "source_locator": card["source_locator"],
                "document_sha256": card["document_sha256"],
                "partition": "development",
                "parser_version": "12.3",
                "sampling_group": group,
                "sampling_reason": reason,
            })
        else:
            private.append(_private_from_prediction(pred, group, reason))
            private[-1]["evidence_id"] = card["evidence_id"]
        manifest_rows.append({
            "evidence_id": card["evidence_id"],
            "accession_number": card["accession_number"],
            "issuer_id": card["issuer_id"],
            "sampling_group": group,
            "sampling_reason": reason,
        })
        return True

    # Group A — prior V12.2 accepted forecasts, including the V12.3 acceptance.
    audit = pd.read_csv(AUDIT) if AUDIT.is_file() else pd.DataFrame()
    group_a = []
    if not audit.empty:
        for row in audit.to_dict(orient="records"):
            if _text(row.get("partition")) != "development":
                continue
            accession = _text(row.get("accession"))
            pred = _best_prediction(v123_dev, accession, _text(row.get("metric")))
            if pred is None:
                prior = v122.loc[
                    v122["accession_number"].astype(str).eq(accession)
                    & v122["classification"].eq("ACCEPTED_ANNUAL_FORECAST")
                ]
                if prior.empty:
                    continue
                pred = prior.iloc[0].to_dict()
            card = _card_from_prediction(pred)
            card["source_locator"] = _text(row.get("evidence_locator")) or card["source_locator"]
            group_a.append((card, pred, "A", "prior_v122_accepted_forecast"))
    for card, pred, group, reason in group_a:
        if len([row for row in manifest_rows if row["sampling_group"] == "A"]) >= 4:
            break
        take(card, pred, group, reason)

    # Group D — two same-issuer same-year pairs, kept together.
    pair_candidates = []
    for issuer, group in dev_opp.groupby("issuer_id"):
        potential = group.loc[group["potential_annual_revenue"] | group["potential_annual_eps"]]
        by_year = {}
        for rec in potential.to_dict(orient="records"):
            for year in str(rec.get("fiscal_years_mentioned") or "").split("|"):
                if year:
                    by_year.setdefault(year, []).append(rec)
        for year, docs in by_year.items():
            unique = []
            seen_acc = set()
            for doc in sorted(docs, key=lambda item: stable_order(item["accession_number"])):
                if doc["accession_number"] in seen_acc:
                    continue
                seen_acc.add(doc["accession_number"])
                unique.append(doc)
            if len(unique) < 2:
                continue
            left_doc, right_doc = unique[0], unique[1]
            left_pred = _best_prediction(v123_dev, left_doc["accession_number"])
            right_pred = _best_prediction(v123_dev, right_doc["accession_number"])
            left = _card_from_prediction(left_pred) if left_pred else _document_card(left_doc)
            right = _card_from_prediction(right_pred) if right_pred else _document_card(right_doc)
            if left["accession_number"] in used_accessions or right["accession_number"] in used_accessions:
                continue
            pair_candidates.append((left, right, left_pred, right_pred, year))
    pair_rows = [(left, right) for left, right, *_ in pair_candidates]
    chosen_pairs = select_pairs(pair_rows, 2, used_evidence, issuer_counts)
    pair_lookup = {
        (left["evidence_id"], right["evidence_id"]): (left_pred, right_pred, year)
        for left, right, left_pred, right_pred, year in pair_candidates
    }
    for left, right in chosen_pairs:
        left_pred, right_pred, year = pair_lookup[(left["evidence_id"], right["evidence_id"])]
        take(left, left_pred, "D", f"same_issuer_same_year_pair:{year}")
        take(right, right_pred, "D", f"same_issuer_same_year_pair:{year}")

    def metric_miss_cards(metric, flag):
        cards = []
        for rec in dev_opp.loc[dev_opp[flag].astype(bool)].to_dict(orient="records"):
            accession = str(rec["accession_number"])
            accepted = v123_dev.loc[
                v123_dev["accession_number"].astype(str).eq(accession)
                & v123_dev["metric"].eq(metric)
                & v123_dev["classification"].eq("ACCEPTED_ANNUAL_FORECAST")
            ]
            if not accepted.empty:
                continue
            pred = _best_prediction(v123_dev, accession, metric)
            card = _card_from_prediction(pred) if pred else _document_card(rec)
            if card["evidence_id"] in used_evidence or card["accession_number"] in used_accessions:
                continue
            cards.append((card, pred))
        return cards

    for metric, flag, group, reason in (
        ("REVENUE", "potential_annual_revenue", "B", "plausible_annual_revenue_miss"),
        ("EPS", "potential_annual_eps", "C", "plausible_annual_eps_miss"),
    ):
        pool = metric_miss_cards(metric, flag)
        chosen = diversified_sample([card for card, _ in pool], 4, used_evidence, issuer_counts)
        lookup = {card["evidence_id"]: pred for card, pred in pool}
        for card in chosen:
            take(card, lookup.get(card["evidence_id"]), group, reason)

    # Group E — document-level discovery misses.
    doc_pool = []
    for rec in dev_opp.loc[dev_opp["document_level_potential"].astype(bool)].to_dict(orient="records"):
        accession = str(rec["accession_number"])
        accepted = v123_dev.loc[
            v123_dev["accession_number"].astype(str).eq(accession)
            & v123_dev["classification"].eq("ACCEPTED_ANNUAL_FORECAST")
        ]
        if not accepted.empty:
            continue
        if accession in used_accessions:
            continue
        local = bool(rec.get("potential_annual_revenue") or rec.get("potential_annual_eps"))
        card = _document_card(rec)
        doc_pool.append((card, None, "document_level_miss" if not local else "document_level_unaccepted"))
    # Prefer true document-level-only misses.
    preferred = [card for card, pred, reason in doc_pool if reason == "document_level_miss"]
    fallback = [card for card, pred, reason in doc_pool if reason != "document_level_miss"]
    chosen_e = diversified_sample(preferred, 4, used_evidence, issuer_counts)
    if len(chosen_e) < 4:
        chosen_e.extend(diversified_sample(fallback, 4 - len(chosen_e), used_evidence | {c["evidence_id"] for c in chosen_e}, issuer_counts))
    reason_lookup = {card["evidence_id"]: reason for card, pred, reason in doc_pool}
    for card in chosen_e:
        take(card, None, "E", reason_lookup.get(card["evidence_id"], "document_level_miss"))

    # Negative controls: development documents without plausible annual guidance.
    controls = []
    for rec in dev_opp.loc[
        ~dev_opp["potential_annual_revenue"].astype(bool)
        & ~dev_opp["potential_annual_eps"].astype(bool)
        & ~dev_opp["document_level_potential"].astype(bool)
    ].to_dict(orient="records"):
        if str(rec["accession_number"]) in used_accessions:
            continue
        controls.append(_document_card(rec))
    if len(selected) < 20:
        for card in diversified_sample(controls, min(2, 20 - len(selected)), used_evidence, issuer_counts):
            take(card, None, "N", "historical_or_non_guidance_control")

    # Backfill to 20 with remaining credible development examples.
    if len(selected) < 20:
        backfill = []
        for rec in dev_opp.loc[dev_opp["potential_annual_revenue"] | dev_opp["potential_annual_eps"] | dev_opp["document_level_potential"]].to_dict(orient="records"):
            if str(rec["accession_number"]) in used_accessions:
                continue
            pred = _best_prediction(v123_dev, rec["accession_number"])
            backfill.append(_card_from_prediction(pred) if pred else _document_card(rec))
        for card in diversified_sample(backfill, 20 - len(selected), used_evidence, issuer_counts):
            pred = _best_prediction(v123_dev, card["accession_number"])
            take(card, pred, "Z", "backfill_development_example")

    selected = selected[:20]
    private = private[:20]
    manifest_rows = manifest_rows[:20]
    fingerprint = _queue_hash(selected)
    for item in selected:
        item["queue_hash"] = fingerprint

    (OUT / "review_queue.json").write_text(json.dumps(selected, indent=2))
    (OUT / "private_predictions.json").write_text(json.dumps(private, indent=2, default=str))
    (OUT / "sample_manifest.json").write_text(json.dumps({
        "seed": SEED,
        "queue_hash": fingerprint,
        "size": len(selected),
        "distinct_issuers": len({item["issuer_id"] for item in selected}),
        "distinct_accessions": len({item["accession_number"] for item in selected}),
        "groups": {group: sum(row["sampling_group"] == group for row in manifest_rows) for group in sorted({row["sampling_group"] for row in manifest_rows})},
        "pairs": sum(1 for row in manifest_rows if row["sampling_group"] == "D") // 2,
        "rows": manifest_rows,
        "note": "Sampling categories are private. The human queue does not contain parser predictions.",
    }, indent=2))
    return {
        "status": "SAMPLED",
        "size": len(selected),
        "queue_hash": fingerprint,
        "distinct_issuers": len({item["issuer_id"] for item in selected}),
        "pairs": sum(1 for row in manifest_rows if row["sampling_group"] == "D") // 2,
        "groups": {group: sum(row["sampling_group"] == group for row in manifest_rows) for group in sorted({row["sampling_group"] for row in manifest_rows})},
    }
