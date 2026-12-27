"""Daily price ingestion for completed HKEX and KRX sessions. No credentials required."""

import argparse
import json
import re
from datetime import UTC, date, datetime, timedelta

import exchange_calendars as xc
import numpy as np
import pandas as pd
import requests
import yfinance as yf

from ..config import CALENDARS, ROOT, load_assets

MARKETS = {"HKEX": ("HKG", "HKD"), "KRX": ("KSC", "KRW")}
FIELDS = ["open", "high", "low", "close", "volume"]
# KRX press release, "KRX Market Closures for June 3 and July 17, 2026".
CLOSED = {"KRX": ["2026-06-03", "2026-07-17"]}


def schedule(exchange, now):
    cal = xc.get_calendar(CALENDARS[exchange])
    local = pd.Timestamp(now).tz_convert(cal.tz).normalize().tz_localize(None)
    start = local - pd.DateOffset(years=2)
    days = cal.schedule.loc[start : local + pd.Timedelta(days=20), ["open", "close"]]
    days = days.drop(pd.to_datetime(CLOSED.get(exchange, [])), errors="ignore")
    if exchange == "KRX" and "2026-11-19" in days.index:
        # CSAT delayed both boundaries by an hour.
        days = days.copy()
        days.loc["2026-11-19", "open"] = pd.Timestamp("2026-11-19T01:00:00Z")
        days.loc["2026-11-19", "close"] = pd.Timestamp("2026-11-19T07:30:00Z")
    # Allow closing auction and price publication time before accepting the day's bar.
    done = days.close + pd.Timedelta(minutes=15) <= now
    return days[done], days[~done].index[0]


def backup(asset, start, end):
    if asset.exchange == "HKEX":
        symbol = "hk" + asset.code
        url = "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get"
        response = requests.get(
            url, params={"param": f"{symbol},day,{start},{end},640,"}, timeout=15
        )
        response.raise_for_status()
        rows = response.json()["data"][symbol]["day"]
        values = [[r[0], r[1], r[3], r[4], r[2], r[5]] for r in rows]
    else:
        url = f"https://api.stock.naver.com/chart/domestic/item/{asset.code}/day"
        response = requests.get(
            url,
            params={
                "startDateTime": f"{start:%Y%m%d}0000",
                "endDateTime": f"{end:%Y%m%d}2359",
            },
            timeout=15,
        )
        response.raise_for_status()
        values = [
            [
                r["localDate"],
                r["openPrice"],
                r["highPrice"],
                r["lowPrice"],
                r["closePrice"],
                r["accumulatedTradingVolume"],
            ]
            for r in response.json()
        ]
    frame = pd.DataFrame(values, columns=["session", *FIELDS])
    frame["session"] = pd.to_datetime(frame.session)
    return frame.set_index("session").astype(float).sort_index(), response.url


def snapshot(asset, folder, now):
    path = folder / asset.price_symbol
    path.mkdir(exist_ok=True, parents=True)
    days, _ = schedule(asset.exchange, now)
    start, end = days.index[0].date(), days.index[-1].date()
    if not (path / "yahoo.parquet").exists():
        ticker = yf.Ticker(asset.price_symbol)
        bars = ticker.history(
            start=start.isoformat(),
            end=(end + timedelta(days=1)).isoformat(),
            interval="1d",
            auto_adjust=False,
            actions=True,
            keepna=True,
            timeout=15,
        )
        if bars.empty:
            raise ValueError(f"No Yahoo bars for {asset.code}")
        meta = ticker.history_metadata
        keys = [
            "symbol",
            "exchangeName",
            "currency",
            "longName",
            "exchangeTimezoneName",
            "regularMarketTime",
            "regularMarketPrice",
        ]
        info = {k: meta.get(k) for k in keys}
        info.update(retrieved_utc=datetime.now(UTC).isoformat(), version=yf.__version__)
        (path / "meta.json").write_text(
            json.dumps(info, default=str, indent=2), encoding="utf8"
        )
        bars.to_parquet(path / "yahoo.parquet")
    if not (path / "reference.parquet").exists():
        ref, url = backup(asset, start, end)
        if ref.empty or ref.index.has_duplicates:
            raise ValueError(f"Invalid reference for {asset.code}")
        (path / "reference.json").write_text(
            json.dumps({"url": url, "retrieved_utc": datetime.now(UTC).isoformat()}),
            encoding="utf8",
        )
        ref.to_parquet(path / "reference.parquet")
    print(asset.price_symbol, "cached", flush=True)


def hkex_check(folder, days, assets):

    targets = days[days.close.dt.hour == 4].index.union(days.index[-1:])
    for day in targets:
        dest = folder / f"hkex-{day.date()}.json"
        if dest.exists() or dest.with_suffix(".unavailable").exists():
            continue
        url = f"https://www.hkex.com.hk/eng/stat/smstat/dayquot/d{day:%y%m%d}e.htm"
        response = requests.get(url, timeout=25)
        if response.status_code == 404:
            dest.with_suffix(".unavailable").write_text(url, encoding="utf8")
            print(day.date(), "HKEX archive unavailable", flush=True)
            continue
        response.raise_for_status()
        text = response.content.decode("latin-1").split('name = "quotations"')[-1]
        records = {}
        for a in assets:
            if a.exchange != "HKEX":
                continue
            item = re.search(
                rf"^[ *]*{int(a.code)} +[^\r\n]+? HKD +([\d.,]+) +[\d.,-]+ +([\d.,]+) +([\d,]+)\s+([\d.,]+) +[\d.,-]+ +([\d.,]+)",
                text,
                re.MULTILINE,
            )
            if item:
                prev, high, vol, close, low = [
                    float(x.replace(",", "")) for x in item.groups()
                ]
                records[a.code] = {
                    "high": high,
                    "volume": vol,
                    "close": close,
                    "low": low,
                    "previous": prev,
                }
        print(day.date(), len(records), "HKEX quotes", flush=True)
        if records:
            dest.write_text(
                json.dumps({"source": url, "quotes": records}, indent=2),
                encoding="utf8",
            )


def valid(frame):
    """Require one coherent trading bar. Never synthesize a missing close."""
    return (
        np.isfinite(frame[FIELDS]).all(axis=1)
        & frame[FIELDS].gt(0).all(axis=1)
        & frame.volume.mod(1).eq(0)
        & frame.high.ge(frame[["open", "close", "low"]].max(axis=1))
        & frame.low.le(frame[["open", "close"]].min(axis=1))
    )


def reconcile(asset, days, bars, ref, info, checks, confirmations=None):
    exchange, currency = MARKETS[asset.exchange]
    zone = str(xc.get_calendar(CALENDARS[asset.exchange]).tz)
    if (
        info["symbol"],
        info["exchangeName"],
        info["currency"],
        info["exchangeTimezoneName"],
    ) != (asset.price_symbol, exchange, currency, zone):
        raise ValueError(f"Unexpected market metadata for {asset.code}")
    bars = bars.copy()
    bars.index = bars.index.tz_convert(zone).tz_localize(None).normalize()
    if bars.index.has_duplicates or ref.index.has_duplicates:
        raise ValueError(f"Duplicate sessions for {asset.code}")
    if len(bars.index.difference(days.index)):
        raise ValueError(f"Unexpected sessions for {asset.code}. Check the calendar.")
    bars = bars.reindex(days.index)
    ref = ref.reindex(days.index)
    primary = bars.rename(columns=str.lower)[FIELDS].astype(float)
    # Both feeds agree on every price, but a few KRX bars have near-zero
    # Yahoo volume. Use the coherent alternate bar, never a future median.
    volume_conflict = (
        (asset.exchange == "KRX")
        & valid(primary)
        & valid(ref)
        & (primary[FIELDS[:4]] - ref[FIELDS[:4]]).abs().le(0.0005).all(axis=1)
        & primary.volume.lt(ref.volume * 0.01)
    )
    # A differing close alone does not justify a correction. The alternate bar
    # must be valid and match the independent dated check for this exact symbol.
    evidence = pd.Series(index=days.index, dtype=float)
    if confirmations is not None and asset.exchange == "KRX":
        matched = confirmations[confirmations.code.eq(asset.code)].set_index("session")
        evidence = matched.regular_close.reindex(days.index)
    confirmed = (
        valid(primary)
        & valid(ref)
        & ref.close.eq(evidence)
        & primary.close.ne(evidence)
        & primary[["open", "high", "low", "volume"]]
        .eq(ref[["open", "high", "low", "volume"]])
        .all(axis=1)
    )
    use_reference = ~valid(primary) | volume_conflict | confirmed
    missing = use_reference & ~valid(ref)
    if missing.any():
        raise ValueError(
            f"{asset.code}: no valid bar for {days.index[missing].date.tolist()}"
        )
    result = primary.copy()
    result.loc[use_reference, FIELDS] = ref.loc[use_reference, FIELDS]
    result.volume = result.volume.astype("int64")
    result[FIELDS[:4]] = result[FIELDS[:4]].round(3)
    result["source"] = np.where(
        use_reference, "tencent" if asset.exchange == "HKEX" else "naver", "yahoo"
    )
    result["yahoo_volume"] = primary.volume.astype("Int64")
    result["yahoo_close"] = primary.close.round(3)
    result["reference_close"] = ref.close
    result["reference_volume"] = ref.volume
    result["volume_conflict"] = volume_conflict
    result["confirmed_correction"] = confirmed
    result["close_disagreement"] = (
        ~use_reference & valid(ref) & (result.close - ref.close).abs().gt(0.0005)
    )
    result["hkex_verified"] = False
    for session, quotes in checks.items():
        if session not in result.index or asset.code not in quotes:
            continue
        for field in ["close", "high", "low", "volume"]:
            if abs(result.at[session, field] - quotes[asset.code][field]) > 0.0005:
                raise ValueError(
                    f"HKEX mismatch for {asset.code} {session.date()} {field}"
                )
        result.at[session, "hkex_verified"] = True
    result["adj_close"] = bars["Adj Close"].where(~use_reference)
    result["dividends"] = bars["Dividends"]
    result["stock_splits"] = bars["Stock Splits"]
    result["action_flag"] = result.dividends.ne(0) | result.stock_splits.ne(0)
    result["open_utc"] = days.open
    result["close_utc"] = days.close
    result["available_utc"] = days.close + pd.Timedelta(minutes=15)
    result["currency"] = currency
    result["exchange"] = asset.exchange
    result["code"] = asset.code
    result["price_symbol"] = asset.price_symbol
    return result.rename_axis("session").reset_index()


def run(mode, day=None, root=ROOT):
    assets = list(load_assets().itertuples())
    if mode == "fetch":
        if day:
            raise ValueError("Use --date only for replay")
        now = datetime.now(UTC)
        folder = root / "data/raw/prices" / now.date().isoformat()
        folder.mkdir(parents=True, exist_ok=True)
        stamp = folder / "cutoff.txt"
        if stamp.exists():
            saved = datetime.fromisoformat(stamp.read_text())
            for exchange in CALENDARS:
                if not schedule(exchange, saved)[0].equals(schedule(exchange, now)[0]):
                    raise ValueError(
                        "Session changed since snapshot. Preserve the earlier cache and fetch on the next UTC date."
                    )
            now = saved
        else:
            stamp.write_text(now.isoformat())
        for asset in assets:
            snapshot(asset, folder, now)
        if not (folder / "hkex-checks-complete.txt").exists():
            hkex_check(folder, schedule("HKEX", now)[0], assets)
            (folder / "hkex-checks-complete.txt").write_text(
                now.isoformat(), encoding="utf8"
            )
    else:
        base = root / "data/raw/prices"
        folder = (
            base / day.isoformat()
            if day
            else max(base.glob("????-??-??"), default=None)
        )
        if not folder or not folder.exists():
            raise ValueError("No price snapshot. Run fetch first.")
        now = datetime.fromisoformat((folder / "cutoff.txt").read_text())

    checks = {
        pd.Timestamp(f.stem[5:]): json.loads(f.read_text())["quotes"]
        for f in folder.glob("hkex-*.json")
    }
    evidence = root / "config/krx_confirmed.csv"
    confirmations = (
        pd.read_csv(evidence, dtype={"code": str}, parse_dates=["session"])
        if evidence.exists()
        else None
    )
    output = []
    totals = []
    for asset in assets:
        days, next_session = schedule(asset.exchange, now)
        path = folder / asset.price_symbol
        meta = json.loads((path / "meta.json").read_text(encoding="utf8"))
        frame = reconcile(
            asset,
            days,
            pd.read_parquet(path / "yahoo.parquet"),
            pd.read_parquet(path / "reference.parquet"),
            meta,
            checks if asset.exchange == "HKEX" else {},
            confirmations,
        )
        output.append(frame)
        last = frame.iloc[-1]
        totals.append(
            {
                "exchange": asset.exchange,
                "code": asset.code,
                "company": asset.name,
                "currency": last.currency,
                "first_session": frame.session.min().date(),
                "last_session": last.session.date(),
                "latest_close": last.close,
                "latest_volume": last.volume,
                "latest_source": last.source,
                "hkex_verified": last.hkex_verified,
                "close_utc": last.close_utc,
                "next_session": next_session.date(),
                "sessions": len(frame),
                "replacements": frame.source.ne("yahoo").sum(),
                "close_disagreements": frame.close_disagreement.sum(),
                "volume_replacements": frame.volume_conflict.sum(),
                "confirmed_corrections": frame.confirmed_correction.sum(),
                "dividend_events": frame.dividends.gt(0).sum(),
                "split_events": frame.stock_splits.gt(0).sum(),
            }
        )
    prices = pd.concat(output, ignore_index=True)
    summary = pd.DataFrame(totals)
    processed = root / "data/processed"
    reports = root / "reports"
    processed.mkdir(parents=True, exist_ok=True)
    reports.mkdir(parents=True, exist_ok=True)
    prices.to_parquet(processed / "prices.parquet", index=False)
    prices[
        [
            "exchange",
            "code",
            "price_symbol",
            "session",
            "currency",
            *FIELDS,
            "source",
            "close_utc",
            "dividends",
            "stock_splits",
            "close_disagreement",
        ]
    ].to_csv(reports / "daily_prices.csv", index=False)
    summary.to_csv(reports / "price_coverage.csv", index=False)
    review = prices.source.ne("yahoo") | prices.close_disagreement | prices.action_flag
    prices[review].to_csv(reports / "price_audit.csv", index=False)
    print(
        summary[
            [
                "code",
                "sessions",
                "last_session",
                "latest_close",
                "replacements",
                "close_disagreements",
            ]
        ].to_string(index=False)
    )
    return prices


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "mode", choices=["fetch", "replay"], default="replay", nargs="?"
    )
    parser.add_argument(
        "--date", type=date.fromisoformat, help="Replay a saved UTC date"
    )
    args = parser.parse_args()
    run(args.mode, args.date)
