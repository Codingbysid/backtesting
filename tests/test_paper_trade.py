"""Tests for paper trading dry-run and incremental live OSINT/NDBC tail refresh."""

import numpy as np
import pandas as pd

import src.data.osint_data as osint_data
from scripts.test_paper_dry_run import run_dry_run


def test_paper_dry_run_is_idempotent(capsys):
    run_dry_run()
    captured = capsys.readouterr()
    assert "DRY-RUN PASSED" in captured.out


def test_parse_ndbc_realtime_text():
    sample = """#YY  MM DD hh mm WDIR WSPD GST  WVHT   DPD   APD MWD   PRES  ATMP  WTMP  DEWP  VIS PTDY  TIDE
#yr  mo dy hr mn degT m/s  m/s     m   sec   sec degT   hPa  degC  degC  degC  nmi  hPa    ft
2026 12 01 12 00  90  5.0  7.0   1.2   sec   sec  MM 1015.0  20.0  19.0  18.0   MM   MM    MM
2026 12 02 12 00 100 10.0 15.0    MM   sec   sec  MM 1012.0  21.0  19.0  18.0   MM   MM    MM
"""
    df = osint_data._parse_ndbc_realtime_text(sample)
    assert list(df.index) == [pd.Timestamp("2026-12-01"), pd.Timestamp("2026-12-02")]
    assert {"avg_sog", "dwell_count"}.issubset(df.columns)
    assert df.loc[pd.Timestamp("2026-12-01"), "avg_sog"] > df.loc[pd.Timestamp("2026-12-02"), "avg_sog"]
    assert df.loc[pd.Timestamp("2026-12-01"), "dwell_count"] == 12.0
    assert df.loc[pd.Timestamp("2026-12-02"), "dwell_count"] == 5.0


def test_refresh_osint_panel_tail_updates_and_respects_staleness(tmp_path, monkeypatch):
    base_idx = pd.date_range("2026-11-25", "2026-11-30", freq="D")
    panel = pd.DataFrame(
        {
            "weather_raw": np.linspace(10.0, 15.0, len(base_idx)),
            "wind_speed_10m_max": np.full(len(base_idx), 10.0),
            "wind_gusts_10m_max": np.full(len(base_idx), 14.0),
            "precipitation_sum": np.zeros(len(base_idx)),
            "article_count": np.full(len(base_idx), 500.0),
            "ovx": np.full(len(base_idx), 35.0),
            "avg_sog": np.full(len(base_idx), 12.0),
            "dwell_count": np.full(len(base_idx), 2.0),
            "buoy_age_days": [0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
            "ais_avg_sog": [np.nan] * len(base_idx),
            "ais_dwell_count": [np.nan] * len(base_idx),
        },
        index=base_idx,
    )

    monkeypatch.setattr(
        osint_data,
        "fetch_open_meteo_recent",
        lambda lat, lon, past_days=14: pd.DataFrame(
            {
                "weather_raw": [22.0, 24.0],
                "wind_speed_10m_max": [20.0, 22.0],
                "wind_gusts_10m_max": [30.0, 32.0],
                "precipitation_sum": [1.0, 0.0],
            },
            index=pd.to_datetime(["2026-12-01", "2026-12-02"]),
        ),
    )
    monkeypatch.setattr(
        osint_data,
        "fetch_ovx",
        lambda s, e: pd.DataFrame({"ovx": [36.5, 37.0]}, index=pd.to_datetime(["2026-12-01", "2026-12-02"])),
    )
    monkeypatch.setattr(
        osint_data,
        "fetch_wiki_attention",
        lambda arts, s, e: pd.DataFrame({"article_count": [650.0]}, index=pd.to_datetime(["2026-12-01"])),
    )
    monkeypatch.setattr(
        osint_data,
        "fetch_ndbc_realtime",
        lambda station="42035": pd.DataFrame(
            {"avg_sog": [10.5, 9.5], "dwell_count": [4.0, 6.0]},
            index=pd.to_datetime(["2026-12-01", "2026-12-02"]),
        ),
    )

    cache_pq = tmp_path / "osint_test.parquet"
    refreshed = osint_data.refresh_osint_panel_tail(
        panel,
        region="us_gulf",
        end_date="2026-12-07",
        max_buoy_staleness_days=3,
        cache_path=str(cache_pq),
    )

    assert cache_pq.exists()
    assert refreshed.index.max() == pd.Timestamp("2026-12-07")
    assert refreshed.loc[pd.Timestamp("2026-12-02"), "weather_raw"] == 24.0
    assert refreshed.loc[pd.Timestamp("2026-12-02"), "article_count"] == 650.0  # ffilled from 12-01
    assert refreshed.loc[pd.Timestamp("2026-12-02"), "buoy_age_days"] == 0.0
    assert refreshed.loc[pd.Timestamp("2026-12-02"), "avg_sog"] == 9.5
    # Staleness guard (> 3 days without new NDBC print masks avg_sog/dwell_count)
    assert refreshed.loc[pd.Timestamp("2026-12-05"), "buoy_age_days"] == 3.0
    assert pd.notna(refreshed.loc[pd.Timestamp("2026-12-05"), "avg_sog"])
    assert refreshed.loc[pd.Timestamp("2026-12-06"), "buoy_age_days"] == 4.0
    assert pd.isna(refreshed.loc[pd.Timestamp("2026-12-06"), "avg_sog"])
    # Sparse AIS columns remain untouched / un-ffilled
    assert refreshed["ais_avg_sog"].isna().all()
