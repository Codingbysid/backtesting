"""Stage-1 prospective guidance region discovery."""

from __future__ import annotations

import re
from dataclasses import dataclass

FORWARD = re.compile(
    r"\b(?:guidance|outlook|forecast(?:s|ed)?|expects?|expected|anticipates?|projects?|"
    r"projected|estimates?|targets?|reaffirms?|reiterates?|raises?|"
    r"increases?\s+(?:its\s+)?guidance|updates?\s+(?:its\s+)?guidance)\b",
    re.I,
)
GUIDANCE_HEADING = re.compile(
    r"\b(?:financial\s+outlook|business\s+outlook|earnings\s+guidance|updated\s+guidance|"
    r"full.year\s+outlook|annual\s+guidance|fiscal\s+year\s+guidance|guidance|outlook)\b",
    re.I,
)
METRIC = re.compile(r"\b(?:revenues?|net\s+sales|total\s+sales|earnings\s+per\s+share|diluted\s+eps|eps)\b", re.I)
HISTORICAL = re.compile(
    r"\b(?:balance\s+sheets?|statements?\s+of\s+(?:operations|income|cash\s+flows)|"
    r"historical\s+results|actual\s+results|reported\s+results|three\s+months\s+ended|"
    r"six\s+months\s+ended|nine\s+months\s+ended|twelve\s+months\s+ended)\b",
    re.I,
)
WITHDRAWAL = re.compile(r"\b(?:withdraws?|withdrawn|suspends?|suspended|rescinds?|no\s+longer\s+provides?)\b", re.I)
PRIOR = re.compile(r"\b(?:prior|previous|previously|former|original|earlier)\b", re.I)
CURRENT = re.compile(r"\b(?:current|updated|revised|new|latest|now\s+expects)\b", re.I)
DISCLAIMER = re.compile(
    r"forward[- ]looking statements|private securities litigation reform act|safe harbor|"
    r"actual results (?:may|could) differ",
    re.I,
)
CONSENSUS = re.compile(r"\b(?:consensus|analysts?|street estimate|bloomberg)\b", re.I)
RECONCILE = re.compile(r"\b(?:reconciliation|reconciles|non-gaap financial measures)\b", re.I)
REAFFIRM = re.compile(r"\b(?:reaffirm\w*|reiterat\w*|maintain\w*)\b", re.I)
SECTION_END = re.compile(
    r"\b(?:conference call|about the company|non-gaap|reconciliation|balance sheet|"
    r"statements? of|investor contact)\b",
    re.I,
)


@dataclass(frozen=True)
class Decision:
    eligible: bool
    reason: str
    role: str


def is_guidance_heading(text: str) -> bool:
    blob = (text or "").strip()
    return bool(blob) and len(blob) <= 80 and bool(GUIDANCE_HEADING.search(blob)) and not HISTORICAL.search(blob)


def is_section_boundary(text: str) -> bool:
    blob = (text or "").strip()
    if not blob or len(blob) > 90:
        return False
    return bool(SECTION_END.search(blob) or HISTORICAL.search(blob))


def classify_region(text="", heading="", caption="", column="", row_label=""):
    local = " ".join(x for x in [row_label, text] if x)
    structure = " ".join(x for x in [heading, caption, column] if x)
    blob = f"{structure} {local}"

    if DISCLAIMER.search(blob):
        return Decision(False, "DISCLAIMER", "NONE")
    if CONSENSUS.search(blob):
        return Decision(False, "CONSENSUS", "CONSENSUS")
    if RECONCILE.search(structure) and not (GUIDANCE_HEADING.search(column) or FORWARD.search(column)):
        return Decision(False, "RECONCILIATION_TABLE", "NONE")

    forward = bool(FORWARD.search(local) or GUIDANCE_HEADING.search(structure) or FORWARD.search(column) or GUIDANCE_HEADING.search(column))
    metric = bool(METRIC.search(local) or METRIC.search(row_label) or METRIC.search(column))

    if WITHDRAWAL.search(local) and (forward or GUIDANCE_HEADING.search(structure) or metric):
        return Decision(True, "WITHDRAWAL", "WITHDRAWN")
    if not metric:
        return Decision(False, "NO_TARGET_METRIC", "NONE")
    if HISTORICAL.search(column) and not (FORWARD.search(column) or GUIDANCE_HEADING.search(column)):
        return Decision(False, "ACTUAL_COLUMN", "ACTUAL")
    if HISTORICAL.search(structure) and not (FORWARD.search(column) or GUIDANCE_HEADING.search(column) or FORWARD.search(local)):
        return Decision(False, "HISTORICAL_REGION", "ACTUAL")
    if not forward:
        return Decision(False, "NO_FORWARD_EVIDENCE", "UNRESOLVED")
    if PRIOR.search(column) and not CURRENT.search(column):
        return Decision(True, "PREVIOUS_GUIDANCE", "PREVIOUS")
    if PRIOR.search(local) and not CURRENT.search(local) and not FORWARD.search(column):
        return Decision(True, "PREVIOUS_GUIDANCE", "PREVIOUS")
    if REAFFIRM.search(local) and not CURRENT.search(local):
        return Decision(True, "REAFFIRMATION", "REAFFIRMED")
    return Decision(True, "PROSPECTIVE_REGION", "CURRENT")
