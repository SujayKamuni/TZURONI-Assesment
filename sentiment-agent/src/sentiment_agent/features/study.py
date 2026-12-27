"""Derive the dated numeric input table for the reproducible market study."""

import json
from datetime import datetime

import numpy as np
import pandas as pd

from ..config import ROOT, load_assets
from ..models.automakers import SELECTED, inputs
from .overnight import domestic, features, history, motor_features, us_panel

BASE = [
    "local_move",
    "basket",
    "market_move",
    "market_day",
    "sector_move",
    "sector_day",
]
ADR = ["adr_move", "adr_spread"]
TECH = [
    "return_5",
    "return_20",
    "rsi_14",
    "macd",
    "macd_signal",
    "bollinger",
    "band_width",
    "volume_z",
    "volatility_5",
    "volatility_20",
    "range",
    "local_relative",
]
EXTERNAL = [
    "index_change",
    "fx_change",
    "crude_change",
    "energy_move",
    "industry_move",
    "industry_day",
]
FUNDS = ("USO", "XLF", "XLY")


def technical(x):
    p = x.close
    change = p.diff()
    up = change.clip(lower=0).rolling(14).sum()
    down = (-change.clip(upper=0)).rolling(14).sum()
    x["rsi_14"] = 100 * up / (up + down).replace(0, np.nan)
    fast = p.ewm(span=12, adjust=False, min_periods=12).mean()
    slow = p.ewm(span=26, adjust=False, min_periods=26).mean()
    x["macd"] = (fast - slow) / p
    x["macd_signal"] = (fast - slow).ewm(span=9, adjust=False, min_periods=9).mean() / p
    mean = p.rolling(20).mean()
    width = p.rolling(20).std()
    x["bollinger"] = (p - mean) / (2 * width.replace(0, np.nan))
    x["band_width"] = 4 * width / mean
    volume = np.log1p(x.volume)
    past = volume.shift().rolling(20)
    x["volume_z"] = (volume - past.mean()) / past.std().replace(0, np.nan)
    for days in (5, 20):
        x[f"return_{days}"] = p.pct_change(days, fill_method=None)
        x[f"volatility_{days}"] = x.local_move.rolling(days).std()
    x["range"] = (x.high - x.low) / p
    x["local_relative"] = x.local_move - x.index_change
    return x


def context_returns(folder, symbol):
    p = folder / (symbol + ".parquet")
    info = json.loads(p.with_suffix(".json").read_text(encoding="utf8"))
    if info.get("symbol") != symbol:
        raise ValueError("Wrong context instrument")
    close = pd.read_parquet(p, columns=["Close"]).Close
    close.index = close.index.tz_localize(None).normalize()
    if close.index.has_duplicates or not close.index.is_monotonic_increasing:
        raise ValueError("Invalid daily input dates")
    return close.where(close.gt(0)).pct_change(fill_method=None)


def lagged(panel, returns, name):
    # A daily FX or oil label is never used on the same UTC date.
    when = name + "_available"
    table = returns.rename(name).reset_index(drop=True).to_frame()
    table[when] = returns.index.tz_localize("UTC") + pd.Timedelta(hours=36)
    table[when] = table[when].astype(panel.cutoff.dtype)
    return pd.merge_asof(
        panel,
        table,
        left_on="cutoff",
        right_on=when,
        direction="backward",
        tolerance=pd.Timedelta(days=4),
    )


def session_data(root):
    early = history(root)
    # Only historical closes whose entire bar passed the existing quality gate are usable.
    parts = []
    for a in load_assets(root / "config/assets.csv").itertuples():
        bar = pd.read_parquet(
            root / "data/raw/overnight/history" / (a.price_symbol + ".parquet")
        )
        bar.index = bar.index.tz_localize(None).normalize()
        parts.append(
            bar[["High", "Low", "Volume"]]
            .rename(columns=str.lower)
            .reset_index(names="session")
            .assign(code=a.code)
        )
    early = early.merge(
        pd.concat(parts), on=["code", "session"], how="left", validate="one_to_one"
    )
    early.loc[early.close.isna(), ["high", "low", "volume"]] = np.nan
    late = pd.read_parquet(root / "data/processed/prices.parquet")
    early = early.loc[early.session < late.session.min()]
    data = pd.concat([early, late[early.columns]], ignore_index=True)
    if data.stock_splits.fillna(0).ne(0).any():
        raise ValueError(
            "Rebase the study at the new stock split before using these data."
        )
    return domestic(data, True)


def build(root=ROOT):
    stamp = max((root / "data/raw/context").glob("????-??-??/complete.txt"))
    folder = stamp.parent
    us, received = inputs(root)
    as_of = datetime.fromisoformat(stamp.read_text(encoding="utf8"))
    funds = us_panel(folder, as_of, symbols=FUNDS)
    us = us.merge(
        funds[["us_session", *FUNDS, *[s + "_open" for s in FUNDS]]],
        on="us_session",
        how="left",
        validate="one_to_one",
    )
    rows = []
    for code, g in session_data(root).groupby("code"):
        x, basic, _ = features(g, us)
        hk = x.exchange.iat[0] == "HKEX"
        if code == SELECTED:
            basic = motor_features(x, basic)
        x = x.rename(columns=dict(zip(basic, BASE, strict=True)))
        if not hk:
            x[ADR] = np.nan
        idx = context_returns(folder, "^HSI" if hk else "^KS11")
        x["index_change"] = x.session.map(idx)
        x = lagged(x, context_returns(folder, "HKD=X" if hk else "KRW=X"), "fx_change")
        x = lagged(x, context_returns(folder, "CL=F"), "crude_change")
        x["energy_move"] = x.USO.pct_change(fill_method=None)
        proxy = {
            "00005": "XLF",
            "000270": "TM",
            "005380": "TM",
            "005930": "SOXX",
            "000660": "SOXX",
        }.get(code, "XLY")
        x["industry_move"] = x[proxy].pct_change(fill_method=None)
        x["industry_day"] = x[proxy] / x[proxy + "_open"] - 1
        x = technical(x)
        # Diagnostics such as target-day index change and reported events never enter X.
        x["target_index_move"] = x.target_session.map(idx)
        x["eps_window"] = False
        p = folder / (code + "-events.json")
        if p.exists():
            for event in json.loads(p.read_text(encoding="utf8"))["events"]:
                t = pd.Timestamp(event)
                x["eps_window"] |= (x.available_utc < t) & x.label_time.ge(t)
        x["features_available"] = x[
            [
                "available_utc",
                "us_available",
                "fx_change_available",
                "crude_change_available",
            ]
        ].max(axis=1)
        if (x.features_available > x.cutoff).any():
            raise ValueError("A predictor arrives too late")
        x["inputs_received"] = max(as_of, received)
        cols = [
            "exchange",
            "code",
            "session",
            "target_session",
            "close",
            "actual_close",
            "actual_return",
            "available_utc",
            "target_open",
            "cutoff",
            "label_time",
            "features_available",
            "inputs_received",
            "active",
            "eps_window",
            "target_index_move",
            *BASE,
            *ADR,
            *TECH,
            *EXTERNAL,
        ]
        rows.append(x[cols])
    result = pd.concat(rows, ignore_index=True)
    result.to_csv(
        root / "reports/study_inputs.csv.gz",
        index=False,
        compression={"method": "gzip", "mtime": 0},
    )
    print("Study inputs", len(result), "rows", flush=True)
    return result


if __name__ == "__main__":
    build()
