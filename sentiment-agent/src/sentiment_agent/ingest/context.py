"""Optional keyless index, sector, currency and energy history for the model study."""

import json
from datetime import UTC, datetime, timedelta
from time import sleep

import yfinance as yf

from ..config import ROOT, load_assets
from .overnight import completed_session

SYMBOLS = {
    "^HSI": "HKD",
    "^KS11": "KRW",
    "KRW=X": "KRW",
    "HKD=X": "HKD",
    "CL=F": "USD",
    "XLF": "USD",
    "XLY": "USD",
    "USO": "USD",
}


def fetch(root=ROOT):
    now = datetime.now(UTC)
    day = completed_session(now)
    folder = root / "data/raw/context" / str(day)
    folder.mkdir(parents=True, exist_ok=True)
    for symbol, currency in SYMBOLS.items():
        p = folder / f"{symbol}.parquet"
        if not p.exists():
            ticker = yf.Ticker(symbol)
            bars = ticker.history(
                start="2022-01-01",
                end=str(day + timedelta(days=1)),
                auto_adjust=False,
                actions=True,
                keepna=True,
                timeout=18,
            )
            info = ticker.history_metadata
            meta = {
                k: info.get(k)
                for k in [
                    "symbol",
                    "exchangeName",
                    "exchangeTimezoneName",
                    "currency",
                    "shortName",
                ]
            }
            if meta["symbol"] != symbol or meta["currency"] != currency or bars.empty:
                raise ValueError("Invalid market data for " + symbol)
            meta.update(
                observed_utc=datetime.now(UTC).isoformat(), version=yf.__version__
            )
            p.with_suffix(".json").write_text(
                json.dumps(meta, indent=2), encoding="utf8"
            )
            bars.to_parquet(p)
            sleep(0.75)
    # Actual reported events are diagnostic annotations only. No future estimates.
    for a in load_assets(root / "config/assets.csv").itertuples():
        p = folder / (a.code + "-events.json")
        if p.exists():
            continue
        try:
            events = yf.Ticker(a.price_symbol).get_earnings_dates(limit=14)
            if events is not None:
                dates = [
                    t.isoformat()
                    for t in events.index[events["Reported EPS"].notna()]
                    if t <= now
                ]
                p.write_text(
                    json.dumps(
                        {"seen": datetime.now(UTC).isoformat(), "events": dates}
                    ),
                    encoding="utf8",
                )
                print(a.code, len(dates), "reported EPS timestamps", flush=True)
        except (ValueError, TypeError, KeyError, RuntimeError):
            print(a.code, "no event annotation", flush=True)
        sleep(0.85)
    (folder / "complete.txt").write_text(datetime.now(UTC).isoformat(), encoding="utf8")


if __name__ == "__main__":
    fetch()
