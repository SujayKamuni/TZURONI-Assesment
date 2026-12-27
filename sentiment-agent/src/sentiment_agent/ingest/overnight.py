"""Opt-in public daily bars for the pre-open model and a disjoint historical check."""

import argparse
import json
from datetime import UTC, datetime, timedelta
from time import sleep

import exchange_calendars as xc
import yfinance as yf

from ..config import ROOT, load_assets

ADRS = {
    "00700": "TCEHY",
    "01810": "XIACY",
    "09988": "BABA",
    "00005": "HSBC",
    "03690": "MPNGY",
}
FUNDS = ("EWY", "SOXX", "EWH", "KWEB")
US = (*ADRS.values(), *FUNDS)
US_DELAY = timedelta(minutes=30)
MOTOR_PEERS = ("TM", "HMC")


def completed_session(now):
    """Return the latest New York trading date past the publication delay."""
    cal = xc.get_calendar("XNYS")
    done = cal.schedule.loc[cal.schedule.close + US_DELAY <= now]
    return done.index[-1].date()


def download(folder, symbol, start, end, currency):
    path = folder / f"{symbol}.parquet"
    if path.exists():
        print(symbol, "cached", flush=True)
        return
    ticker = yf.Ticker(symbol)
    bars = ticker.history(
        start=start,
        end=end,
        auto_adjust=False,
        actions=True,
        interval="1d",
        keepna=True,
        timeout=18,
    )
    info = ticker.history_metadata
    if bars.empty or info.get("symbol") != symbol or info.get("currency") != currency:
        raise ValueError(f"Missing data or inconsistent symbol/currency for {symbol}")
    zone = {"USD": "America/New_York", "HKD": "Asia/Hong_Kong", "KRW": "Asia/Seoul"}[
        currency
    ]
    if info["exchangeTimezoneName"] != zone:
        raise ValueError(f"Wrong timezone for {symbol}")
    folder.mkdir(parents=True, exist_ok=True)
    meta = {
        k: info.get(k)
        for k in (
            "symbol",
            "currency",
            "exchangeTimezoneName",
            "longName",
            "exchangeName",
        )
    }
    meta.update(
        start=start,
        end_exclusive=end,
        observed_utc=datetime.now(UTC).isoformat(),
        version=yf.__version__,
    )
    path.with_suffix(".json").write_text(
        json.dumps(meta, indent=2, default=str), encoding="utf8"
    )
    bars.to_parquet(path)
    print(
        symbol,
        info.get("longName"),
        len(bars),
        str(bars.index.max().date()),
        flush=True,
    )
    sleep(0.6)


def fetch(mode, root=ROOT):
    now = datetime.now(UTC)
    base = root / "data/raw/overnight"
    if mode == "us":
        session = completed_session(now)
        # A second run after today's close must not reuse a morning cache.
        # Older snapshots were named by date of collection, including weekends.
        latest = max(base.glob("????-??-??/complete.txt"), default=None)
        if latest is not None:
            received = datetime.fromisoformat(latest.read_text(encoding="utf8"))
            if received <= now and completed_session(received) == session:
                print("US session", session, "cached")
                return
        folder = base / session.isoformat()
        end = (session + timedelta(days=1)).isoformat()
        jobs = [(symbol, "2022-01-01", end, "USD") for symbol in US]
    elif mode == "sector":
        session = completed_session(now)
        folder = root / "data/raw/sector" / str(session)
        end = (session + timedelta(days=1)).isoformat()
        jobs = [(symbol, "2022-01-01", end, "USD") for symbol in MOTOR_PEERS]
    elif mode == "history":
        folder = base / "history"
        jobs = [
            (
                a.price_symbol,
                "2022-01-01",
                "2024-12-25",
                "HKD" if a.exchange == "HKEX" else "KRW",
            )
            for a in load_assets().itertuples()
        ]
    else:
        raise ValueError("Choose us, sector or history")
    if (folder / "complete.txt").exists():
        print(mode, "cached")
        return
    errors = []
    for job in jobs:
        try:
            download(folder, *job)
        except (ValueError, KeyError, OSError) as exc:
            print(str(exc), flush=True)
            errors.append(job[0])
    if errors:
        raise ValueError(f"Review incomplete daily bars for {errors}")
    (folder / "complete.txt").write_text(datetime.now(UTC).isoformat(), encoding="utf8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["us", "history", "sector"])
    fetch(parser.parse_args().mode)
