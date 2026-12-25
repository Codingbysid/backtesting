"""Incremental SEC Form 4 and 8-K updates stored outside frozen research caches."""

from __future__ import annotations

import json
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import requests

from src.event_alpha.config import EQUITY_UNIVERSE
from src.event_alpha_v10.config import resolve_sec_user_agent
from src.event_alpha_final.config import LIVE_DIR
from src.event_alpha_final.data import MANIFEST_DIR, ensure_live_dirs, write_snapshot

FILING_DIR = LIVE_DIR / "filings"
MIN_INTERVAL = 0.15


class SecClient:
    def __init__(self):
        self.user_agent = resolve_sec_user_agent()
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": self.user_agent, "Accept-Encoding": "gzip, deflate"})
        self._last = 0.0

    def get(self, url, timeout=25):
        last_error = None
        for attempt in range(4):
            wait = MIN_INTERVAL - (time.monotonic() - self._last)
            if wait > 0:
                time.sleep(wait)
            self._last = time.monotonic()
            try:
                resp = self.session.get(url, timeout=timeout)
                if resp.status_code in {429, 500, 502, 503, 504}:
                    time.sleep(1.5 * (attempt + 1))
                    continue
                resp.raise_for_status()
                return resp
            except Exception as exc:
                last_error = exc
                time.sleep(1.5 * (attempt + 1))
        raise RuntimeError(f"SEC request failed: {url}: {last_error}")


def _cik_map():
    universe = pd.read_csv("outputs/event_alpha_v5/universe_sp500.csv")
    mapping = {}
    for row in universe.itertuples(index=False):
        ticker = str(row.ticker)
        if ticker in EQUITY_UNIVERSE and pd.notna(row.cik):
            mapping[ticker] = int(row.cik)
    missing = [t for t in EQUITY_UNIVERSE if t not in mapping]
    return mapping, missing


def _local(tag):
    return tag.split("}", 1)[-1]


def parse_form4_purchases(xml_text, ticker, cik, accession, filing_date, acceptance):
    rows = []
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return rows
    owners = []
    for node in root.iter():
        if _local(node.tag) == "reportingOwnerCik" and node.text:
            owners.append(node.text.strip())
        if _local(node.tag) == "rptOwnerName" and node.text:
            owner_name = node.text.strip()
    owner_cik = owners[0] if owners else ""
    owner_name = locals().get("owner_name", "")
    relationship = []
    for node in root.iter():
        name = _local(node.tag)
        if name in {"isDirector", "isOfficer", "isTenPercentOwner"} and str(node.text).strip() in {"1", "true", "True"}:
            relationship.append(name)
    for node in root.iter():
        if _local(node.tag) != "nonDerivativeTransaction":
            continue
        code = None
        shares = None
        price = None
        trans_date = None
        for child in node.iter():
            label = _local(child.tag)
            if label == "transactionCode" and child.text:
                code = child.text.strip()
            elif label == "transactionShares":
                for g in child:
                    if _local(g.tag) == "value" and g.text:
                        shares = g.text.strip()
            elif label == "transactionPricePerShare":
                for g in child:
                    if _local(g.tag) == "value" and g.text:
                        price = g.text.strip()
            elif label == "transactionDate":
                for g in child:
                    if _local(g.tag) == "value" and g.text:
                        trans_date = g.text.strip()
        if code != "P":
            continue
        try:
            qty = float(shares)
            px = float(price) if price not in (None, "") else 0.0
        except (TypeError, ValueError):
            continue
        rows.append(
            {
                "ACCESSION_NUMBER": accession,
                "DOCUMENT_TYPE": "4",
                "FILING_DATE": filing_date,
                "TRANS_DATE": trans_date,
                "ISSUERCIK": int(cik),
                "ticker": ticker,
                "RPTOWNERCIK": owner_cik,
                "RPTOWNERNAME": owner_name,
                "RPTOWNER_RELATIONSHIP": ",".join(relationship),
                "TRANS_CODE": "P",
                "TRANS_SHARES": qty,
                "TRANS_PRICEPERSHARE": px,
                "dollar_value": qty * px,
                "is_amendment": False,
                "acceptance_utc": acceptance,
            }
        )
    return rows


def update_sec_filings(asof=None):
    ensure_live_dirs()
    FILING_DIR.mkdir(parents=True, exist_ok=True)
    asof = pd.Timestamp(asof or pd.Timestamp.utcnow().tz_localize(None)).normalize()
    client = SecClient()
    cik_map, missing_cik = _cik_map()
    cached_form4 = pd.read_parquet("outputs/event_alpha_v5/sec_form4_purchases.parquet")
    cached_earn = pd.read_parquet("outputs/event_alpha_v5/earnings_8k.parquet")
    last_form4 = pd.to_datetime(cached_form4["FILING_DATE"]).max()
    last_earn = pd.to_datetime(cached_earn["FILING_DATE"]).max()
    live_form4_path = FILING_DIR / "form4_live.parquet"
    live_earn_path = FILING_DIR / "earnings_live.parquet"
    existing_form4 = pd.read_parquet(live_form4_path) if live_form4_path.exists() else pd.DataFrame()
    existing_earn = pd.read_parquet(live_earn_path) if live_earn_path.exists() else pd.DataFrame()
    known_acc = set(cached_form4["ACCESSION_NUMBER"].astype(str)) | set(cached_earn["ACCESSION_NUMBER"].astype(str))
    if not existing_form4.empty:
        known_acc |= set(existing_form4["ACCESSION_NUMBER"].astype(str))
    if not existing_earn.empty:
        known_acc |= set(existing_earn["ACCESSION_NUMBER"].astype(str))

    new_form4 = []
    new_earn = []
    errors = []
    cutoff = min(last_form4, last_earn) - pd.Timedelta(days=7)
    for ticker, cik in cik_map.items():
        url = f"https://data.sec.gov/submissions/CIK{cik:010d}.json"
        cache = FILING_DIR / f"submissions_{cik:010d}.json"
        try:
            resp = client.get(url)
            cache.write_bytes(resp.content)
            payload = resp.json()
        except Exception as exc:
            errors.append({"ticker": ticker, "error": str(exc)})
            continue
        recent = payload.get("filings", {}).get("recent", {})
        forms = recent.get("form", [])
        accs = recent.get("accessionNumber", [])
        accepts = recent.get("acceptanceDateTime", [])
        items = recent.get("items", [""] * len(forms))
        dates = recent.get("filingDate", [])
        primaries = recent.get("primaryDocument", [""] * len(forms))
        n = min(len(forms), len(accs), len(dates))
        for i in range(n):
            filing_date = pd.Timestamp(dates[i])
            if filing_date < cutoff or filing_date > asof:
                continue
            form = str(forms[i]).upper()
            acc = str(accs[i])
            acceptance = str(accepts[i]) if i < len(accepts) else ""
            item_str = str(items[i]) if i < len(items) and items[i] is not None else ""
            if form in {"8-K", "8-K/A"} and "2.02" in item_str and acc not in known_acc:
                new_earn.append(
                    {
                        "ticker": ticker,
                        "cik": int(cik),
                        "ACCESSION_NUMBER": acc,
                        "FILING_DATE": str(filing_date.date()),
                        "acceptance_utc": acceptance or None,
                        "items": item_str,
                        "form": form,
                    }
                )
                known_acc.add(acc)
            if form in {"4", "4/A"} and acc not in known_acc:
                primary = str(primaries[i]) if i < len(primaries) else ""
                acc_clean = acc.replace("-", "")
                xml_url = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{acc_clean}/{primary}"
                try:
                    xml_resp = client.get(xml_url)
                    rows = parse_form4_purchases(xml_resp.text, ticker, cik, acc, str(filing_date.date()), acceptance)
                    new_form4.extend(rows)
                    known_acc.add(acc)
                except Exception as exc:
                    errors.append({"ticker": ticker, "accession": acc, "error": str(exc)})

    form4 = pd.concat([existing_form4, pd.DataFrame(new_form4)], ignore_index=True) if new_form4 or not existing_form4.empty else pd.DataFrame(new_form4)
    earn = pd.concat([existing_earn, pd.DataFrame(new_earn)], ignore_index=True) if new_earn or not existing_earn.empty else pd.DataFrame(new_earn)
    if not form4.empty:
        form4 = form4.drop_duplicates(["ACCESSION_NUMBER", "RPTOWNERCIK", "TRANS_DATE", "TRANS_SHARES"], keep="first")
        form4.to_parquet(live_form4_path, index=False)
    if not earn.empty:
        earn = earn.drop_duplicates("ACCESSION_NUMBER", keep="first")
        earn.to_parquet(live_earn_path, index=False)
    status = {
        "retrieved_utc": datetime.now(timezone.utc).isoformat(),
        "status": "OK" if not errors else "PARTIAL_DATA",
        "new_form4_rows": int(len(new_form4)),
        "new_earnings_rows": int(len(new_earn)),
        "missing_cik": missing_cik,
        "errors": errors[:20],
        "error_count": len(errors),
    }
    if errors and not new_form4 and not new_earn and len(errors) >= len(cik_map):
        status["status"] = "DATA_BLOCKED"
    write_snapshot("filings", str(asof.date()), status)
    (MANIFEST_DIR / "filings.json").write_text(json.dumps(status, indent=2, default=str), encoding="utf-8")
    return status


def combined_form4():
    cached = pd.read_parquet("outputs/event_alpha_v5/sec_form4_purchases.parquet")
    live_path = FILING_DIR / "form4_live.parquet"
    if live_path.exists():
        live = pd.read_parquet(live_path)
        if not live.empty:
            cached = pd.concat([cached, live], ignore_index=True)
            cached = cached.drop_duplicates(["ACCESSION_NUMBER", "RPTOWNERCIK", "TRANS_DATE", "TRANS_SHARES"], keep="first")
    return cached


def combined_earnings():
    cached = pd.read_parquet("outputs/event_alpha_v5/earnings_8k.parquet")
    live_path = FILING_DIR / "earnings_live.parquet"
    if live_path.exists():
        live = pd.read_parquet(live_path)
        if not live.empty:
            cached = pd.concat([cached, live], ignore_index=True)
            cached = cached.drop_duplicates("ACCESSION_NUMBER", keep="first")
    return cached
