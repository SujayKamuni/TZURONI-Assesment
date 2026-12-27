"""Local settings. Reading credentials never authorizes a live request."""
import os
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[2]
CALENDARS = {"HKEX": "XHKG", "KRX": "XKRX"}
WINDOW_DAYS = 10


@dataclass(frozen=True)
class Credentials:
    apify_token: str = field(default="", repr=False)
    exa_api_key: str = field(default="", repr=False)

    @classmethod
    def load(cls, path: Path = ROOT / ".env"):
        values = dotenv_values(path, interpolate=False)

        def get(name):
            return (os.getenv(name, values.get(name)) or "").strip()

        return cls(get("APIFY_TOKEN"), get("EXA_API_KEY"))


def load_assets(path: Path = ROOT / "config/assets.csv") -> pd.DataFrame:
    assets = pd.read_csv(path, dtype="string", keep_default_na=False)
    columns = ["exchange", "code", "price_symbol", "name", "keywords"]
    if list(assets.columns) != columns:
        raise ValueError("Unexpected asset columns")
    for column in columns:
        assets[column] = assets[column].str.strip()
    if assets.eq("").any().any():
        raise ValueError("Blank asset field")
    if assets.groupby("exchange").size().to_dict() != dict.fromkeys(CALENDARS, 5):
        raise ValueError("Expected five stocks each for HKEX and KRX")
    if assets.duplicated(["exchange", "code"]).any() or assets.price_symbol.duplicated().any():
        raise ValueError("Duplicate asset")
    for row in assets.itertuples():
        hk = row.exchange == "HKEX"
        if not (row.code.isascii() and row.code.isdigit() and len(row.code) == (5 if hk else 6)):
            raise ValueError(f"Invalid code for {row.name}")
        expected = f"{int(row.code):04d}.HK" if hk else f"{row.code}.KS"
        if row.price_symbol != expected:
            raise ValueError(f"Price symbol mismatch for {row.name}")
    return assets
