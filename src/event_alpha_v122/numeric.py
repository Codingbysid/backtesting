"""Decimal guidance-value extraction. Ranges come only from the local observation."""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

UNIT_SCALE = {
    "thousand": Decimal("1000"),
    "million": Decimal("1000000"),
    "billion": Decimal("1000000000"),
    "trillion": Decimal("1000000000000"),
}
UNIT_WORD = re.compile(r"\b(thousands?|millions?|billions?|trillions?)\b", re.I)
FY_RANGE = re.compile(r"\b(?:FY\s*)?(?:19|20)\d{2}\s*[-–/]\s*(?:(?:19|20)?\d{2})\b", re.I)
PERCENT = re.compile(r"%|\bpercent\b|\bbasis points?\b", re.I)
RANGE_RE = re.compile(
    r"(?P<lp>\()?\s*(?P<c1>\$|USD)?\s*(?P<n1>-?\d[\d,]*(?:\.\d+)?)\s*(?P<u1>billion|million|thousand|bn|mm)?\s*(?P<rp1>\))?"
    r"\s*(?:-|–|—|to|through)\s*"
    r"(?P<lp2>\()?\s*(?P<c2>\$|USD)?\s*(?P<n2>-?\d[\d,]*(?:\.\d+)?)\s*(?P<u2>billion|million|thousand|bn|mm)?\s*(?P<rp2>\))?",
    re.I,
)
POINT_RE = re.compile(
    r"(?:approximately|about|at least|no less than|at most|no more than|up to|of|be)\s+(?P<lp>\()?\s*(?P<c>\$|USD)?\s*(?P<n>-?\d[\d,]*(?:\.\d+)?)\s*(?P<u>billion|million|thousand)?\s*(?P<rp>\))?",
    re.I,
)
LOWER_RE = re.compile(r"\b(?:at least|no less than|greater than|above)\b", re.I)
UPPER_RE = re.compile(r"\b(?:at most|no more than|less than|up to|below)\b", re.I)
CURRENCY = re.compile(r"\b(USD|EUR|GBP|CAD|JPY)\b")


def parse_number(value):
    if value is None:
        return None
    text = str(value).strip().replace(",", "").replace("$", "").replace("−", "-").replace("\u00a0", "")
    if text.startswith("(") and text.endswith(")"):
        text = "-" + text[1:-1]
    try:
        number = Decimal(text)
    except InvalidOperation:
        return None
    return number if number.is_finite() else None


def canon_unit(word):
    if not word:
        return None
    text = str(word).strip().lower()
    text = {"bn": "billion", "mm": "million"}.get(text, text)
    if text.endswith("s"):
        text = text[:-1]
    return text if text in UNIT_SCALE else None


def units_in(text):
    found = []
    for match in UNIT_WORD.finditer(text or ""):
        unit = canon_unit(match.group(1))
        if unit and unit not in found:
            found.append(unit)
    return found


def _signed(number, left, right):
    raw = f"({number})" if left and right else number
    return parse_number(raw)


def extract_estimate(text: str) -> dict | None:
    blob = text or ""
    if FY_RANGE.search(blob) and not re.search(r"[$]|billion|million|thousand", blob, re.I):
        return {"reject": "FISCAL_YEAR_RANGE"}
    if PERCENT.search(blob) and not re.search(r"\$\s*\d", blob):
        return {"reject": "PERCENT_ONLY"}
    match = RANGE_RE.search(blob)
    if match:
        low = _signed(match.group("n1"), match.group("lp"), match.group("rp1"))
        high = _signed(match.group("n2"), match.group("lp2"), match.group("rp2"))
        if low is not None and high is not None and low > high and low < 0 and high < 0:
            low, high = high, low
        u1, u2 = canon_unit(match.group("u1")), canon_unit(match.group("u2"))
        if u1 and u2 and u1 != u2:
            return {"reject": "CONFLICTING_UNITS"}
        if low is None or high is None:
            return None
        if Decimal("1990") <= low <= Decimal("2100") and Decimal("1990") <= high <= Decimal("2100") and not (match.group("c1") or match.group("c2") or u1 or u2):
            return {"reject": "FISCAL_YEAR_RANGE"}
        return {
            "estimate_type": "RANGE",
            "low": low,
            "high": high,
            "unit": u1 or u2,
            "dollar": bool(match.group("c1") or match.group("c2")),
            "span": match.group(0),
        }
    point = POINT_RE.search(blob)
    if point and (LOWER_RE.search(blob) or UPPER_RE.search(blob)):
        number = _signed(point.group("n"), point.group("lp"), point.group("rp"))
        kind = "LOWER_BOUND" if LOWER_RE.search(blob) else "UPPER_BOUND"
        return {"estimate_type": kind, "low": number if kind == "LOWER_BOUND" else None, "high": number if kind == "UPPER_BOUND" else None, "unit": canon_unit(point.group("u")), "dollar": bool(point.group("c")), "span": point.group(0)}
    if point and re.search(r"\b(?:approximately|about|point)\b", blob, re.I):
        number = _signed(point.group("n"), point.group("lp"), point.group("rp"))
        return {"estimate_type": "POINT", "low": number, "high": number, "unit": canon_unit(point.group("u")), "dollar": bool(point.group("c")), "span": point.group(0)}
    return None


def resolve_unit(explicit, local, column, caption, heading):
    layers = [units_in(explicit or ""), units_in(local or ""), units_in(column or ""), units_in(caption or ""), units_in(heading or "")]
    chosen = None
    for layer in layers:
        if len(layer) > 1:
            return None, "CONFLICTING_UNITS"
        if len(layer) == 1:
            if chosen and chosen != layer[0]:
                return None, "CONFLICTING_UNITS"
            chosen = layer[0]
    if chosen:
        for layer in layers:
            if layer and layer != [chosen]:
                return None, "CONFLICTING_UNITS"
        return chosen, ""
    return None, "MISSING_REVENUE_UNIT"


def resolve_currency(text, dollar):
    codes = []
    for item in CURRENCY.findall(text or ""):
        if item.upper() not in codes:
            codes.append(item.upper())
    if re.search(r"[€£¥]", text or "") and (dollar or "USD" in codes):
        return "", "CONFLICTING_CURRENCY"
    if dollar and any(code != "USD" for code in codes):
        return "", "CONFLICTING_CURRENCY"
    if len(codes) > 1:
        return "", "CONFLICTING_CURRENCY"
    if len(codes) == 1:
        return codes[0], ""
    if (dollar or re.search(r"\bdollars?\b", text or "", re.I)) and not re.search(r"\b(euro|yen|sterling|foreign currency)\b", text or "", re.I):
        return "USD", ""
    return "", "MISSING_CURRENCY"


def scale_revenue(number, unit):
    if number is None or unit not in UNIT_SCALE:
        return None
    return number * UNIT_SCALE[unit]


def midpoint(low, high):
    if low is None or high is None or low > high:
        return None
    return (low + high) / Decimal("2")
