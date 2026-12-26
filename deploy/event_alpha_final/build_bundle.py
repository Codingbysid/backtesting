"""Build and verify the isolated Event Alpha V9.0 Final v1.0.4 release bundle."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BUNDLE_DIR = ROOT / "outputs" / "event_alpha_final" / "release_bundle_v104"
ARCHIVE_PATH = ROOT / "outputs" / "event_alpha_final" / "release_bundle_v104.tar.xz"
MANIFEST_PATH = ROOT / "outputs" / "event_alpha_final" / "release_bundle_v104" / "manifest.json"

EXCLUDED_DIRS = {"__pycache__", ".git", ".pytest_cache", "tests", "reports", "sec_cache", "backups", "logs", "dry_run", "audit", "launch_audit", "release_audit", "release_bundle", "release_bundle_v104"}
EXCLUDED_SUFFIXES = (".pyc", ".pyo", ".sqlite", ".sqlite-wal", ".sqlite-shm", ".db", ".html", ".log", ".env")
EXCLUDED_NAMES = {".env", "paper_trading.db", "event_alpha_v9_final.sqlite", "credentials", "secrets.json"}

# Runtime source directories (research-free except required direct import dependencies)
# Exact runtime import closure directories (no v11/v12/research bloat)
SRC_COPY_DIRS = (
    "src/ccfa_v2",
    "src/ccfa_v2_1",
    "src/ccfa_v3",
    "src/event_alpha",
    "src/event_alpha_v4",
    "src/event_alpha_v5",
    "src/event_alpha_v7",
    "src/event_alpha_v71",
    "src/event_alpha_v72",
    "src/event_alpha_v8",
    "src/event_alpha_v81",
    "src/event_alpha_v9",
    "src/event_alpha_final",
    "event_v6",
    "config/event_alpha_final",
)

SINGLE_FILES = (
    "src/__init__.py",
    "src/strategy.py",
    "src/ccfa_strategy.py",
    "src/event_alpha_v10/__init__.py",
    "src/event_alpha_v10/config.py",
    "scripts/__init__.py",
    "scripts/paper_trade_us_gulf.py",
    "scripts/event_alpha/__init__.py",
    "scripts/event_alpha/run_v5_alpha.py",
    "deploy/event_alpha_final/__init__.py",
    "deploy/event_alpha_final/handler.py",
    "deploy/event_alpha_final/persist.py",
    "deploy/event_alpha_final/requirements.txt",
)

# Minimal required warm-up cache files (matches verified runtime imports)
WARMUP_PATHS = (
    "outputs/event_alpha/ohlcv_2016_2026.parquet",
    "outputs/event_alpha/sec_form4_purchases_2016_2026.parquet",
    "outputs/event_alpha_v5/earnings_8k.parquet",
    "outputs/event_alpha_v5/sec_form4_purchases.parquet",
    "outputs/event_alpha_v5/universe_sp500.csv",
    "outputs/event_v7/etf_ohlcv.parquet",
    *(f"outputs/event_v71/rates/tbill_{yr}.csv" for yr in range(2015, 2027)),
)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _should_skip(rel: Path) -> bool:
    if any(part in EXCLUDED_DIRS for part in rel.parts):
        return True
    if rel.name in EXCLUDED_NAMES:
        return True
    if rel.name.startswith("test_") or rel.name.endswith("_test.py"):
        return True
    if rel.suffix.lower() in EXCLUDED_SUFFIXES:
        return True
    return False


def _copy_tree_filtered(src_root: Path, rel_dir: str, dst_root: Path) -> int:
    src = src_root / rel_dir
    if not src.exists():
        return 0
    copied = 0
    for item in sorted(src.rglob("*")):
        if not item.is_file():
            continue
        rel = item.relative_to(src_root)
        if _should_skip(rel):
            continue
        target = dst_root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(item, target)
        copied += 1
    return copied


def build_bundle(out_dir: Path = BUNDLE_DIR, archive_path: Path = ARCHIVE_PATH) -> dict:
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    # Copy required runtime packages
    for d in SRC_COPY_DIRS:
        _copy_tree_filtered(ROOT, d, out_dir)

    # Copy single required files
    for rel_str in SINGLE_FILES:
        src = ROOT / rel_str
        if src.is_file():
            dst = out_dir / rel_str
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)

    # Copy minimal warm-up cache files (auto-discover from existing release_bundle if present)
    warmup_copied = []
    for rel_str in WARMUP_PATHS:
        src = ROOT / rel_str
        if src.is_file():
            dst = out_dir / rel_str
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            warmup_copied.append(rel_str)

    # Ensure no outputs/event_alpha/raw or SQLite/DB files exist inside bundle
    all_files = []
    for item in sorted(out_dir.rglob("*")):
        if not item.is_file():
            continue
        rel = item.relative_to(out_dir)
        assert not rel.name.endswith((".sqlite", ".db")), f"Forbidden DB in bundle: {rel}"
        all_files.append({
            "path": str(rel),
            "bytes": int(item.stat().st_size),
            "sha256": _sha256_file(item),
        })

    git_sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    sys.path.insert(0, str(ROOT))
    from src.event_alpha_final.config import config_hash, load_config
    from src.event_alpha_final.decisions import ENGINE_VERSION

    manifest = {
        "bundle_name": "release_bundle_v104",
        "source_git_sha": git_sha,
        "engine_version": ENGINE_VERSION,
        "config_hash": config_hash(load_config()),
        "build_timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "file_count": len(all_files),
        "total_bytes": sum(f["bytes"] for f in all_files),
        "warmup_files": warmup_copied,
        "bundle_sha256": "",
        "files": all_files,
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    # Build compressed archive
    if archive_path.exists():
        archive_path.unlink()
    with tarfile.open(archive_path, mode="w:xz") as tf:
        for item in sorted(out_dir.rglob("*")):
            if item.is_file():
                tf.add(item, arcname=str(item.relative_to(out_dir)))

    bundle_sha = _sha256_file(archive_path)
    manifest["bundle_sha256"] = bundle_sha
    manifest["archive_bytes"] = int(archive_path.stat().st_size)
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    (archive_path.parent / "release_bundle_v104.manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    (archive_path.parent / "release_bundle_v104.sha256").write_text(f"{bundle_sha}  {archive_path.name}\n", encoding="utf-8")

    return manifest


def verify_isolated_startup(archive_path: Path = ARCHIVE_PATH) -> dict:
    """Extract bundle into isolated temp dir and verify imports & config hash without repo outputs."""
    with tempfile.TemporaryDirectory(prefix="ea_v104_iso_") as tmp:
        tmp_path = Path(tmp)
        with tarfile.open(archive_path, mode="r:xz") as tf:
            tf.extractall(tmp_path, filter="data")
        env = dict(os.environ)
        env["PYTHONPATH"] = str(tmp_path)
        code = (
            "from src.event_alpha_final.config import load_config, config_hash; "
            "from src.event_alpha_final.decisions import ENGINE_VERSION; "
            "from src.event_alpha_final.provenance import ExecutionProvenance, validate_execution_timing; "
            "from src.event_alpha_final.targets import independent_causal_scale_series, next_etf_targets; "
            "from src.event_alpha_final.runner import account_snapshot, phase_preflight; "
            "from deploy.event_alpha_final.handler import ALLOWED_PHASES, validate_phase; "
            "import json; "
            "cfg = load_config(); "
            "print(json.dumps({'ok': True, 'engine': ENGINE_VERSION, 'cfg_hash': config_hash(cfg), 'phases': sorted(ALLOWED_PHASES)}))"
        )
        out = subprocess.check_output([sys.executable, "-c", code], cwd=tmp_path, env=env, text=True).strip()
        return json.loads(out)


def main() -> int:
    manifest = build_bundle()
    iso = verify_isolated_startup()
    print(json.dumps({
        "file_count": manifest["file_count"],
        "total_mb": round(manifest["total_bytes"] / (1024 * 1024), 2),
        "archive_mb": round(manifest["archive_bytes"] / (1024 * 1024), 2),
        "bundle_sha256": manifest["bundle_sha256"],
        "isolated_startup": iso,
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
