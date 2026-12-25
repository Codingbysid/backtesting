"""Frozen five-ETF defensive sleeve."""

from src.event_alpha_v71.run import etf_target_on_eval
from src.event_alpha_v8.etf import ORIGINAL_ETFS
from src.event_alpha_v81.etf_returns import share_account_sleeve_returns


def defensive_targets(closes, calendar, delay_bars=0):
    if list(ORIGINAL_ETFS) != ["TLT", "IEF", "GLD", "DBC", "UUP"]:
        raise ValueError("Original ETF universe changed")
    return etf_target_on_eval(closes, calendar, delay_bars=delay_bars)


def defensive_share_returns(opens, closes, calendar):
    return share_account_sleeve_returns(opens, closes, calendar)
