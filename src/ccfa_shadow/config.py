"""Frozen configuration for CCFA forward shadow accounts (disabled by default)."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import json
from pathlib import Path

SHADOW_STRATEGIES = ("P4_80_20_basket_rv", "P6_70_30_mod_rv")
BENCHMARK_STRATEGY = "V1_production"
ALL_SHADOW_BOOKS = SHADOW_STRATEGIES + (BENCHMARK_STRATEGY,)


@dataclass(frozen=True)
class ShadowAccountConfig:
    strategy_name: str
    db_path: str
    initial_capital: float = 100_000.0
    description: str = ""


@dataclass(frozen=True)
class ShadowSystemConfig:
    enabled: bool = False
    mode: str = "SHADOW_DISABLED"
    forward_start_date: str | None = None
    initial_capital_usd: float = 100_000.0
    accounts: tuple[ShadowAccountConfig, ...] = (
        ShadowAccountConfig(
            strategy_name="P4_80_20_basket_rv",
            db_path="outputs/ccfa_shadow/shadow_p4_80_20_basket_rv.sqlite",
            initial_capital=100_000.0,
            description="80% tanker-basket CCFA fade/friction + 20% nested point-in-time RV",
        ),
        ShadowAccountConfig(
            strategy_name="P6_70_30_mod_rv",
            db_path="outputs/ccfa_shadow/shadow_p6_70_30_mod_rv.sqlite",
            initial_capital=100_000.0,
            description="70% moderate-gate CCFA (H3) + 30% nested point-in-time RV",
        ),
        ShadowAccountConfig(
            strategy_name="V1_production",
            db_path="outputs/ccfa_shadow/shadow_v1_benchmark.sqlite",
            initial_capital=100_000.0,
            description="Read-only forward V1 baseline comparison book (never touches live V1 DB)",
        ),
    )


DEFAULT_CONFIG_PATH = Path("outputs/ccfa_shadow/shadow_config.json")


def write_default_shadow_config(path: Path = DEFAULT_CONFIG_PATH) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    cfg = ShadowSystemConfig(enabled=False, mode="SHADOW_DISABLED")
    payload = asdict(cfg)
    payload["note"] = (
        "Disabled by default. Do NOT enable or touch V1/AWS without explicit approval. "
        "No historical profit backfilling: forward_start_date enforces fresh $100,000 start."
    )
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return path


def load_shadow_config(path: Path = DEFAULT_CONFIG_PATH) -> dict:
    if not path.exists():
        write_default_shadow_config(path)
    return json.loads(path.read_text(encoding="utf-8"))
