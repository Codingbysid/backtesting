"""Scoped currency evidence. A bare dollar sign is not USD."""

from __future__ import annotations

import re

CODE = re.compile(r"\b(USD|CAD|EUR|GBP)\b|(US\$)|(C\$)|([€£¥])")
DECLARATION = re.compile(
    r"\b(?:U\.S\. dollars?|US dollars?|reporting currency is the U\.S\. dollar|"
    r"Canadian dollars?|in millions of dollars|dollars in millions)\b",
    re.I,
)
FOREIGN = re.compile(r"\b(?:euro|yen|sterling|Canadian dollar|CAD|EUR|GBP|JPY)\b|[€£¥]|C\$", re.I)


def _codes(text):
    found = []
    for match in CODE.finditer(text or ""):
        token = match.group(0).upper()
        mapping = {"US$": "USD", "C$": "CAD", "€": "EUR", "£": "GBP", "¥": "JPY"}
        code = mapping.get(match.group(0), token if token in {"USD", "CAD", "EUR", "GBP"} else mapping.get(token, ""))
        if code and code not in found:
            found.append(code)
    return found


def resolve_currency(local, table, section, filing, prior_currency=None):
    for scope, text in (("LOCAL", local), ("TABLE", table), ("SECTION", section), ("FILING", filing)):
        codes = _codes(text)
        if len(codes) > 1:
            return "", "CONFLICTING_CURRENCY", scope
        if len(codes) == 1:
            return codes[0], "", scope
        if DECLARATION.search(text or ""):
            if FOREIGN.search(text or "") and not re.search(r"U\.S\. dollar|US dollar|USD", text or "", re.I):
                return "", "CONFLICTING_CURRENCY", scope
            if re.search(r"Canadian dollar", text or "", re.I):
                return "CAD", "", scope
            return "USD", "", scope
    if prior_currency and not FOREIGN.search(" ".join([local or "", table or "", section or "", filing or ""])):
        return prior_currency, "", "PRIOR_ISSUER"
    if "$" in (local or "") and not DECLARATION.search(" ".join([local or "", table or "", section or "", filing or ""])):
        return "", "UNSUPPORTED_DOLLAR_SIGN", "LOCAL"
    return "", "MISSING_CURRENCY", "NONE"


def filing_currency(document_text):
    text = document_text or ""
    if re.search(r"\b(?:U\.S\. dollars?|US dollars?|reporting currency is the U\.S\. dollar)\b", text, re.I):
        if FOREIGN.search(text) and re.search(r"\b(?:CAD|EUR|GBP|C\$)\b", text):
            return None
        return "USD"
    if re.search(r"\bCanadian dollars?\b", text, re.I) and not re.search(r"\bU\.S\. dollars?\b", text, re.I):
        return "CAD"
    return None
