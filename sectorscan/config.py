"""Settings: config.toml defaults, overridable by env vars and CLI flags."""
from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from pathlib import Path


@dataclass
class Settings:
    host: str = "127.0.0.1"
    port: int = 11111
    rate_limit_safety: float = 0.9
    max_retries: int = 3
    tickers_file: str = "tickers.txt"
    output_dir: str = "output"
    autype: str = "qfq"  # "qfq" | "none"
    lookback_days: int = 430
    include_target_day_in_avg_volume: bool = False


def load_settings(path: str | Path | None = "config.toml") -> Settings:
    s = Settings()
    if path and Path(path).exists():
        with open(path, "rb") as f:
            raw = tomllib.load(f)
        futu, run = raw.get("futu", {}), raw.get("run", {})
        for key, val in {**futu, **run}.items():
            if hasattr(s, key):
                setattr(s, key, val)
    s.host = os.environ.get("FUTU_HOST", s.host)
    s.port = int(os.environ.get("FUTU_PORT", s.port))
    return s
