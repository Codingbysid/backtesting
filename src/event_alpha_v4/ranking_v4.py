"""Expanding-window purged walk-forward conditional expected net return ranker.

Formula:
    E[R_net] = P(win) * mu_pos - (1 - P(win)) * mu_neg - cost_rt

Zero-leakage rules:
  - Training folds contain ONLY resolved candidate trades with `exit_date <= train_end_date`.
  - Test fold starts strictly at `train_end_idx + embargo_bars`.
  - Frozen holdout (`signal_date >= frozen_start`) is scored ONCE with the end-2024 model.
  - Warmup dates (`signal_date < cal[min_train_bars + embargo_bars]`) emit zero admitted trades.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from src.event_alpha.config import EventAlphaConfig
from src.event_alpha.signals import EventCandidate
from src.event_alpha_v4.signals_v4 import FEATURE_COLUMNS, extract_causal_event_features


def _build_clf() -> Pipeline:
    return Pipeline(
        [
            ("impute", SimpleImputer(strategy="median")),
            ("scale", StandardScaler()),
            ("model", LogisticRegression(C=0.1, max_iter=500, random_state=42)),
        ]
    )


def _build_reg() -> Pipeline:
    return Pipeline(
        [
            ("impute", SimpleImputer(strategy="median")),
            ("scale", StandardScaler()),
            ("model", Ridge(alpha=50.0)),
        ]
    )


def _fit_and_score_block(
    X_train: np.ndarray,
    y_gross_train: np.ndarray,
    X_test: np.ndarray,
    cost_rt: float,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, dict[str, np.ndarray]]:
    y_win = (y_gross_train > cost_rt).astype(int)
    pos_mask = y_win == 1
    neg_mask = y_win == 0

    clf_coef = np.zeros(X_train.shape[1], dtype=float)
    pos_coef = np.zeros(X_train.shape[1], dtype=float)
    neg_coef = np.zeros(X_train.shape[1], dtype=float)

    if len(np.unique(y_win)) >= 2 and pos_mask.sum() >= 10 and neg_mask.sum() >= 10:
        clf = _build_clf()
        clf.fit(X_train, y_win)
        p_win = clf.predict_proba(X_test)[:, 1]
        clf_coef = clf.named_steps["model"].coef_[0].copy()
    else:
        base_p = float(np.mean(y_win)) if len(y_win) else 0.5
        p_win = np.full(len(X_test), base_p, dtype=float)

    if pos_mask.sum() >= 15:
        reg_pos = _build_reg()
        reg_pos.fit(X_train[pos_mask], y_gross_train[pos_mask])
        mu_pos = np.clip(reg_pos.predict(X_test), 0.001, 0.25)
        pos_coef = reg_pos.named_steps["model"].coef_.copy()
    else:
        fallback_pos = float(np.mean(y_gross_train[pos_mask])) if pos_mask.any() else 0.03
        mu_pos = np.full(len(X_test), float(np.clip(fallback_pos, 0.001, 0.25)), dtype=float)

    if neg_mask.sum() >= 15:
        reg_neg = _build_reg()
        reg_neg.fit(X_train[neg_mask], np.abs(y_gross_train[neg_mask]))
        mu_neg = np.clip(reg_neg.predict(X_test), 0.001, 0.25)
        neg_coef = reg_neg.named_steps["model"].coef_.copy()
    else:
        fallback_neg = float(np.mean(np.abs(y_gross_train[neg_mask]))) if neg_mask.any() else 0.03
        mu_neg = np.full(len(X_test), float(np.clip(fallback_neg, 0.001, 0.25)), dtype=float)

    exp_net = p_win * mu_pos - (1.0 - p_win) * mu_neg - cost_rt
    return p_win, mu_pos, mu_neg, exp_net, {"clf": clf_coef, "pos": pos_coef, "neg": neg_coef}


def build_oos_ranked_events(
    candidates: list[EventCandidate],
    panels: dict[str, pd.DataFrame],
    form4_purchases: pd.DataFrame | None,
    cfg: EventAlphaConfig,
    min_train_bars: int = 504,
    step_bars: int = 126,
    embargo_bars: int = 5,
    cost_rt: float | None = None,
    frozen_start: str = "2025-01-01",
    return_diagnostics: bool = False,
) -> tuple[list[EventCandidate], pd.DataFrame] | tuple[list[EventCandidate], pd.DataFrame, dict]:
    """
    Build strictly out-of-sample ranked EventCandidates using expanding purged walk-forward.

    Returns `(admitted_events, audit_df)` (or `(admitted_events, audit_df, model_diag)` when
    `return_diagnostics=True`).
    """
    if cost_rt is None:
        cost_rt = 2.0 * float(cfg.one_way_cost_bps) / 10_000.0

    cal = pd.DatetimeIndex(panels["open"].index).sort_values().unique()
    n_bars = len(cal)
    date_to_pos = {d: i for i, d in enumerate(cal)}
    opens = panels["open"]

    if not candidates:
        empty = pd.DataFrame()
        return ([], empty, {}) if return_diagnostics else ([], empty)

    feats = extract_causal_event_features(candidates, panels, form4_purchases)

    # Resolve realized forward Next-Open label strictly for training resolved past trades
    sig_dates = np.empty(len(candidates), dtype="datetime64[ns]")
    exit_dates = np.full(len(candidates), np.datetime64("NaT"), dtype="datetime64[ns]")
    gross_rets = np.full(len(candidates), np.nan, dtype=float)
    valid_label = np.zeros(len(candidates), dtype=bool)
    sig_pos_arr = np.full(len(candidates), -1, dtype=int)

    for idx, ev in enumerate(candidates):
        sd = pd.Timestamp(ev.signal_date).normalize()
        sig_dates[idx] = np.datetime64(sd)
        p = date_to_pos.get(sd)
        if p is None or ev.ticker not in opens.columns:
            continue
        sig_pos_arr[idx] = p
        ent_i = p + 1
        ex_i = ent_i + ev.hold_bars
        if ent_i >= n_bars or ex_i >= n_bars:
            continue
        o0 = float(opens.iat[ent_i, opens.columns.get_loc(ev.ticker)])
        o1 = float(opens.iat[ex_i, opens.columns.get_loc(ev.ticker)])
        if np.isfinite(o0) and o0 > 0.0 and np.isfinite(o1) and o1 > 0.0:
            gross_rets[idx] = o1 / o0 - 1.0
            exit_dates[idx] = np.datetime64(cal[ex_i])
            valid_label[idx] = True

    X_all = feats[list(FEATURE_COLUMNS)].to_numpy(dtype=float)

    frozen_ts = pd.Timestamp(frozen_start)
    frozen_pos = int(cal.searchsorted(frozen_ts, side="left"))
    last_pre_frozen_idx = max(0, min(frozen_pos - 1, n_bars - 1))

    # Build expanding walk-forward folds strictly before frozen_start
    folds: list[tuple[str, int, int, int]] = []
    fold_num = 0
    cur_train_end = min_train_bars
    while cur_train_end < last_pre_frozen_idx - embargo_bars:
        fold_num += 1
        test_start = cur_train_end + embargo_bars
        test_end = min(test_start + step_bars, frozen_pos)
        if test_start < test_end:
            folds.append((f"WF_{fold_num:02d}", cur_train_end, test_start, test_end))
        cur_train_end += step_bars

    # Final frozen holdout fold trained ONCE on end-2024 resolved trades
    if frozen_pos < n_bars and last_pre_frozen_idx >= min_train_bars:
        folds.append(("FROZEN_2025_2026", last_pre_frozen_idx, frozen_pos, n_bars))

    audit_rows: list[dict] = []
    admitted: list[EventCandidate] = []
    fold_coefs: list[dict] = []

    for fold_id, train_end_idx, test_start_idx, test_end_idx in folds:
        train_end_dt = np.datetime64(cal[train_end_idx])
        test_start_dt = np.datetime64(cal[test_start_idx])
        test_end_dt = np.datetime64(cal[test_end_idx - 1])

        # STRICT PURGE: only trades that completely exited on or before train_end_dt
        tr_mask = valid_label & (~np.isnat(exit_dates)) & (exit_dates <= train_end_dt)
        te_mask = (sig_dates >= test_start_dt) & (sig_dates <= test_end_dt) & (sig_pos_arr >= 0)

        n_tr = int(tr_mask.sum())
        n_te = int(te_mask.sum())
        if n_tr < 30 or n_te == 0:
            continue

        te_indices = np.where(te_mask)[0]
        p_win, mu_pos, mu_neg, exp_net, coefs = _fit_and_score_block(
            X_all[tr_mask],
            gross_rets[tr_mask],
            X_all[te_indices],
            cost_rt=cost_rt,
        )
        fold_coefs.append(
            {
                "fold_id": fold_id,
                "train_end": str(cal[train_end_idx].date()),
                "test_start": str(cal[test_start_idx].date()),
                "test_end": str(cal[test_end_idx - 1].date()),
                "n_train": n_tr,
                "n_test": n_te,
                "clf_coef": dict(zip(FEATURE_COLUMNS, np.round(coefs["clf"], 4).tolist())),
                "pos_coef": dict(zip(FEATURE_COLUMNS, np.round(coefs["pos"], 4).tolist())),
                "neg_coef": dict(zip(FEATURE_COLUMNS, np.round(coefs["neg"], 4).tolist())),
            }
        )

        for k, idx in enumerate(te_indices):
            ev = candidates[idx]
            realized_gross = float(gross_rets[idx]) if np.isfinite(gross_rets[idx]) else np.nan
            realized_net = realized_gross - cost_rt if np.isfinite(realized_gross) else np.nan
            is_admitted = bool(exp_net[k] > 0.0)
            audit_rows.append(
                {
                    "signal_date": str(pd.Timestamp(ev.signal_date).date()),
                    "sleeve": ev.sleeve,
                    "ticker": ev.ticker,
                    "sector": ev.sector,
                    "hold_bars": int(ev.hold_bars),
                    "fold_id": fold_id,
                    "train_end": str(cal[train_end_idx].date()),
                    "n_train": n_tr,
                    "p_win": float(p_win[k]),
                    "mu_pos": float(mu_pos[k]),
                    "mu_neg": float(mu_neg[k]),
                    "expected_net_ret": float(exp_net[k]),
                    "realized_net_ret": realized_net,
                    "admitted": is_admitted,
                }
            )
            if is_admitted:
                admitted.append(
                    EventCandidate(
                        sleeve=ev.sleeve,
                        ticker=ev.ticker,
                        sector=ev.sector,
                        signal_date=ev.signal_date,
                        hold_bars=ev.hold_bars,
                        score=float(exp_net[k]),
                        reason=f"E_net={exp_net[k]*1e4:+.0f}bp,p={p_win[k]:.2f}|{ev.reason}",
                    )
                )

    admitted.sort(key=lambda e: (e.signal_date, -e.score, e.ticker, e.sleeve))
    audit_df = pd.DataFrame(audit_rows)
    if return_diagnostics:
        return admitted, audit_df, {"folds": fold_coefs, "cost_rt": cost_rt}
    return admitted, audit_df
