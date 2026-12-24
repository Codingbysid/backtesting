"""High-recall guidance opportunity diagnostic. Regex hits are not ground truth."""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

import pandas as pd

from src.event_alpha_v122.document_context import extract_document_context
from src.event_alpha_v122.provenance import issuer_split

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "outputs" / "event_v123"
CACHE = ROOT / "outputs" / "event_v12" / "sec_cache"
MANIFEST = ROOT / "outputs" / "event_v12" / "document_manifest.parquet"
V122 = ROOT / "outputs" / "event_v122" / "predictions.parquet"

FORWARD_RE = re.compile(
    r"\b(?:guidance|outlook|forecast(?:s|ed)?|expect(?:s|ed)?|anticipate(?:s|d)?|"
    r"project(?:s|ed)?|reaffirm(?:s|ed)?|reiterate(?:s|d)?|raise(?:s|d)?|"
    r"update(?:s|d)?|revise(?:s|d)?)\b",
    re.I,
)
ANNUAL_RE = re.compile(
    r"\b(?:full[\s-]?year|fiscal\s+year|FY\s*['’]?\d{2,4}|year\s+ending|"
    r"annual\s+(?:guidance|outlook)|20\d{2}\s+(?:guidance|outlook))\b",
    re.I,
)
REVENUE_RE = re.compile(r"\b(?:revenues?|net\s+sales|total\s+sales|consolidated\s+sales)\b", re.I)
EPS_RE = re.compile(
    r"\b(?:eps|earnings\s+per\s+share|earnings\s+per\s+diluted\s+share|"
    r"diluted\s+earnings\s+per\s+share|adjusted\s+diluted\s+eps)\b",
    re.I,
)
VALUE_RE = re.compile(
    r"(?:US\$|\$|USD\s*)?\(?\d[\d,]*(?:\.\d+)?\)?(?:\s*(?:million|billion|thousand))?",
    re.I,
)
YEAR_RE = re.compile(r"\b(?:FY\s*)?(20\d{2})\b", re.I)


def discovery_flags(text):
    text = str(text or "")
    return {
        "forward": bool(FORWARD_RE.search(text)),
        "annual": bool(ANNUAL_RE.search(text)),
        "revenue": bool(REVENUE_RE.search(text)),
        "eps": bool(EPS_RE.search(text)),
        "numeric": bool(VALUE_RE.search(text)),
    }


def summarize_regions(regions):
    counts = Counter()
    for region in regions:
        flags = discovery_flags(region)
        counts["regions"] += 1
        if flags["forward"]:
            counts["prospective"] += 1
        if flags["forward"] and flags["annual"]:
            counts["annual_prospective"] += 1
        for metric in ("revenue", "eps"):
            if flags["forward"] and flags["annual"] and flags[metric] and flags["numeric"]:
                counts[f"potential_{metric}"] += 1
    return dict(counts)


def _exhibit_path(accession: str):
    folder = CACHE / str(accession).replace("-", "")
    if not folder.is_dir():
        return None
    files = [path for path in folder.iterdir() if path.name not in {"index.htm", "meta.json"}]
    return files[0] if len(files) == 1 else None


def _potential(flags) -> bool:
    return bool(flags["forward"] and flags["annual"] and flags["numeric"] and (flags["revenue"] or flags["eps"]))


def diagnose() -> dict:
    OUT.mkdir(parents=True, exist_ok=True)
    if not MANIFEST.is_file():
        return {"status": "DATA_BLOCKED", "reason": "MANIFEST_MISSING"}
    manifest = pd.read_parquet(MANIFEST)
    split = issuer_split(str(int(cik)).zfill(10) for cik in manifest["cik"])
    verified = manifest.loc[manifest["status"].eq("VERIFIED_EX99_1")]
    accepted = pd.read_parquet(V122) if V122.is_file() else pd.DataFrame()
    accepted_by_acc = {}
    if not accepted.empty:
        hit = accepted.loc[accepted["classification"].eq("ACCEPTED_ANNUAL_FORECAST")]
        accepted_by_acc = hit.groupby("accession_number").size().to_dict()

    regions = []
    documents = []
    for row in verified.itertuples(index=False):
        path = _exhibit_path(row.accession_number)
        if path is None:
            continue
        cik = str(int(row.cik)).zfill(10)
        context = extract_document_context(path.read_bytes())
        paragraphs = context["paragraphs"]
        local_regions = []
        for i, paragraph in enumerate(paragraphs):
            prev = paragraphs[i - 1]["text"] if i else ""
            nxt = paragraphs[i + 1]["text"] if i + 1 < len(paragraphs) else ""
            for level, text in (
                ("paragraph", paragraph["text"]),
                ("paragraph_heading", f"{paragraph.get('section') or ''} {prev if len(prev) < 90 else ''} {paragraph['text']}"),
                ("adjacent", f"{paragraph['text']} {nxt}"),
            ):
                flags = discovery_flags(text)
                local_regions.append({"level": level, "text": text, **flags})
        for table in context["tables"]:
            headers = []
            for cell in table["cells"]:
                if cell.get("header") or cell.get("origin_row", 99) < 2:
                    headers.append(cell.get("text") or "")
            table_text = " ".join([table.get("section") or "", table.get("caption") or "", " ".join(headers)])
            # Headers only. Do not attach unrelated table numbers to a metric.
            flags = discovery_flags(table_text)
            local_regions.append({"level": "table_headers", "text": table_text, **flags})
        doc_flags = discovery_flags(context["document_text"])
        years = sorted(set(YEAR_RE.findall(context["document_text"])))
        potential_rev = any(r["forward"] and r["annual"] and r["revenue"] and r["numeric"] and r["level"] != "adjacent" for r in local_regions) or (
            doc_flags["forward"] and doc_flags["annual"] and doc_flags["revenue"] and doc_flags["numeric"]
        )
        # Document-level is coverage only; exhibit opportunity uses local regions, with document flag stored separately.
        local_rev = any(r["level"] in {"paragraph", "paragraph_heading", "table_headers"} and r["forward"] and r["annual"] and r["revenue"] and r["numeric"] for r in local_regions)
        local_eps = any(r["level"] in {"paragraph", "paragraph_heading", "table_headers"} and r["forward"] and r["annual"] and r["eps"] and r["numeric"] for r in local_regions)
        local_annual = any(r["level"] in {"paragraph", "paragraph_heading"} and r["forward"] and r["annual"] for r in local_regions)
        for item in local_regions:
            regions.append({
                "issuer_id": row.issuer_id,
                "ticker": row.ticker,
                "cik": cik,
                "accession_number": row.accession_number,
                "acceptance_utc": str(row.acceptance_utc),
                "partition": split[cik],
                "level": item["level"],
                "forward": item["forward"],
                "annual": item["annual"],
                "revenue": item["revenue"],
                "eps": item["eps"],
                "numeric": item["numeric"],
                "potential": _potential(item),
            })
        documents.append({
            "issuer_id": row.issuer_id,
            "ticker": row.ticker,
            "cik": cik,
            "accession_number": row.accession_number,
            "acceptance_utc": str(row.acceptance_utc),
            "partition": split[cik],
            "fiscal_years_mentioned": "|".join(years[:8]),
            "local_annual_prospective": local_annual,
            "potential_annual_revenue": local_rev,
            "potential_annual_eps": local_eps,
            "document_level_potential": bool(doc_flags["forward"] and doc_flags["annual"] and doc_flags["numeric"] and (doc_flags["revenue"] or doc_flags["eps"])),
            "accepted_annual_v122": int(accepted_by_acc.get(row.accession_number, 0)),
            "sec_link": f"https://www.sec.gov/Archives/edgar/data/{int(row.cik)}/{str(row.accession_number).replace('-', '')}/{path.name}",
        })

    docs = pd.DataFrame(documents)
    region_frame = pd.DataFrame(regions)
    docs.to_csv(OUT / "document_opportunity.csv", index=False)
    region_frame.to_parquet(OUT / "potential_guidance_regions.parquet", index=False)

    issuer_rows = []
    for issuer, group in docs.groupby("issuer_id"):
        years = set()
        for value in group["fiscal_years_mentioned"].fillna(""):
            years.update(y for y in str(value).split("|") if y)
        # Repeat opportunity: same issuer, same mentioned year, at least two potential annual exhibits.
        year_hits = {}
        for rec in group.itertuples(index=False):
            if not (rec.potential_annual_revenue or rec.potential_annual_eps):
                continue
            for year in str(rec.fiscal_years_mentioned or "").split("|"):
                if year:
                    year_hits.setdefault(year, set()).add(rec.accession_number)
        repeat_years = sum(1 for accs in year_hits.values() if len(accs) >= 2)
        issuer_rows.append({
            "issuer_id": issuer,
            "ticker": group["ticker"].iloc[0],
            "partition": group["partition"].iloc[0],
            "verified_exhibits": int(len(group)),
            "fiscal_years_represented": len(years),
            "potential_annual_revenue_exhibits": int(group["potential_annual_revenue"].sum()),
            "potential_annual_eps_exhibits": int(group["potential_annual_eps"].sum()),
            "potential_same_year_repeat_disclosures": repeat_years,
            "issuer_year_repeat_opportunities": repeat_years,
            "accepted_annual_forecasts_v122": int(group["accepted_annual_v122"].sum()),
            "potential_missed_guidance_regions": int(
                region_frame.loc[
                    region_frame["issuer_id"].eq(issuer)
                    & region_frame["potential"]
                    & region_frame["level"].isin(["paragraph", "paragraph_heading", "table_headers"])
                ].shape[0]
            ),
        })
    issuers = pd.DataFrame(issuer_rows)
    issuers.to_csv(OUT / "issuer_opportunity.csv", index=False)
    summary = {
        "status": "DIAGNOSED",
        "verified_exhibits": int(len(docs)),
        "plausible_annual_guidance_documents": int((docs["potential_annual_revenue"] | docs["potential_annual_eps"] | docs["local_annual_prospective"]).sum()),
        "potential_annual_revenue_exhibits": int(docs["potential_annual_revenue"].sum()),
        "potential_annual_eps_exhibits": int(docs["potential_annual_eps"].sum()),
        "document_level_potential_documents": int(docs["document_level_potential"].sum()),
        "issuer_year_repeat_opportunities": int(issuers["issuer_year_repeat_opportunities"].sum()) if not issuers.empty else 0,
        "region_counts": summarize_regions(region_frame.loc[region_frame["level"].eq("paragraph"), "text"].tolist()) if "text" in region_frame else summarize_regions([]),
        "note": "Regex discovery is an optimistic coverage diagnostic, not human-confirmed ground truth.",
    }
    # summarize_regions expects raw text; recompute from flags already stored.
    local = region_frame.loc[region_frame["level"].isin(["paragraph", "paragraph_heading", "table_headers"])]
    summary["local_potential_regions"] = int(local["potential"].sum()) if not local.empty else 0
    (OUT / "diagnose_summary.json").write_text(__import__("json").dumps(summary, indent=2))
    return summary
