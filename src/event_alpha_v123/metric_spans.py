"""Metric-aware span extraction. Do not split monetary ranges on 'and'."""

from __future__ import annotations

import re

METRIC_PATTERNS = {
    "REVENUE": re.compile(r"\b(?:total\s+revenues?|revenues?|net\s+sales|consolidated\s+sales|total\s+sales)\b", re.I),
    "EPS": re.compile(
        r"\b(?:(?:adjusted|non[- ]gaap|gaap)\s+)?(?:diluted\s+)?(?:eps|earnings\s+per\s+(?:diluted\s+)?share)\b",
        re.I,
    ),
}
PRIOR_SPLIT = re.compile(r"\b(?:compared (?:to|with)|versus|vs\.?)\b", re.I)
NUMBER = re.compile(r"\d")


def metric_anchors(text):
    anchors = []
    for metric, pattern in METRIC_PATTERNS.items():
        for match in pattern.finditer(text or ""):
            anchors.append({"metric": metric, "start": match.start(), "end": match.end(), "label": match.group(0)})
    anchors.sort(key=lambda x: (x["start"], -x["end"]))
    # Drop anchors fully contained in a longer earlier anchor.
    kept = []
    for anchor in anchors:
        if kept and anchor["start"] < kept[-1]["end"]:
            continue
        kept.append(anchor)
    return kept


def metric_regions(text):
    text = text or ""
    anchors = metric_anchors(text)
    regions = []
    if not anchors and NUMBER.search(text):
        return []
    # Leading numbers before the first metric can belong to that metric.
    for i, anchor in enumerate(anchors):
        start = 0 if i == 0 else anchor["start"]
        next_start = anchors[i + 1]["start"] if i + 1 < len(anchors) else len(text)
        # If the next metric is introduced after a conjunction, keep the current span local.
        local = text[anchor["start"]:next_start].strip()
        prefix = text[:anchor["start"]].strip()
        if i == 0 and NUMBER.search(prefix) and not metric_anchors(prefix):
            local = text[:next_start].strip()
        regions.append({
            **anchor,
            "local_text": local,
            "prefix": prefix,
            "metric_start": anchor["start"],
            "metric_end": anchor["end"],
        })
    return regions


def sentence_regions(sentence):
    parts = PRIOR_SPLIT.split(sentence or "", maxsplit=1)
    current = metric_regions(parts[0])
    previous = []
    if len(parts) == 2:
        previous = metric_regions(parts[1])
        if not previous and current:
            # Prior clause may omit the metric noun and inherit the current metric.
            previous = [{**current[0], "local_text": parts[1].strip(), "prefix": parts[0].strip(), "role_hint": "PREVIOUS"}]
        for item in previous:
            item["role_hint"] = "PREVIOUS"
    for item in current:
        item["role_hint"] = "CURRENT"
        item["shared_prefix"] = ""
    # Shared verb and fiscal context remain in the prefix of later metrics.
    return current + previous
